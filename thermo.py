"""Winter thermodynamics, copied from the RRFS+HRRR Winter Weather Blender (thermo.py): wet-bulb and revised Bourgouin (Birk et al. 2021).
Profiles are (L, ...) arrays, index 0 = surface.  Units: hPa, degC, m, J/kg."""
import numpy as np

G = 9.80665
RD = 287.04
T0 = 273.15
ENERGY = G / T0


def es_water(tc):
    """Saturation vapor pressure over water (hPa), Bolton (1980)."""
    return 6.112 * np.exp(17.67 * tc / (tc + 243.5))


def es_ice(tc):
    """Saturation vapor pressure over ice (hPa)."""
    return 6.112 * np.exp(22.46 * tc / (tc + 272.62))


def rh_ice(tc, rh):
    """Relative humidity (%) with respect to ice, from RH w.r.t. water.  Equal to RH at or above 0 degC."""
    ratio = np.where(tc < 0, es_water(tc) / es_ice(np.minimum(tc, 0.0)), 1.0)
    return rh * ratio


def wetbulb(tc, rh, p):
    """Wet-bulb temperature (degC).  Stull (2011) first guess refined by Newton steps on the psychrometer equation."""
    rh = np.clip(rh, 0.5, 100.0)
    e = rh / 100.0 * es_water(tc)
    tw = (tc * np.arctan(0.151977 * np.sqrt(rh + 8.313659)) + np.arctan(tc + rh) - np.arctan(rh - 1.676331)
          + 0.00391838 * rh ** 1.5 * np.arctan(0.023101 * rh) - 4.686035)
    for _ in range(3):
        a = 6.6e-4 * (1.0 + 1.15e-3 * tw)
        f = es_water(tw) - a * p * (tc - tw) - e
        fp = es_water(tw) * 17.67 * 243.5 / (tw + 243.5) ** 2 + a * p
        tw = tw - f / fp
    return np.minimum(tw, tc).astype(np.float32)


def _segments(a, b, dz):
    """Split each linear layer a->b (thickness dz) at its zero crossing.

    Returns ((sign_lo, area_lo), (sign_hi, area_hi)); areas are in degC*m, sign is +1/-1/0.  Non-crossing layers put everything in the lo segment.
    """
    cross = (a * b) < 0
    denom = np.where(cross, a - b, 1.0)
    f = np.where(cross, a / denom, 1.0)
    s_mid = np.sign(a + b)
    area_mid = 0.5 * (np.abs(a) + np.abs(b)) * dz
    sign_lo = np.where(cross, np.sign(a), s_mid)
    area_lo = np.where(cross, 0.5 * np.abs(a) * f * dz, area_mid)
    sign_hi = np.where(cross, np.sign(b), 0.0)
    area_hi = np.where(cross, 0.5 * np.abs(b) * (1.0 - f) * dz, 0.0)
    return (sign_lo, area_lo), (sign_hi, area_hi)


def melt_refreeze(tw, dz):
    """Wet-bulb melting and refreezing energies for Bourgouin-type precipitation-type diagnosis.

    Returns dict(surfw, pe, ne_hw) in degC*m: surface-based warm layer, elevated warm area (summed over layers above the surface warm layer), and the
    sub-freezing area between the surface (or the top of the surface warm layer) and the top of the highest warm layer.
    """
    L = tw.shape[0]
    shape = tw.shape[1:]
    in_run = tw[0] > 0
    surfw = np.zeros(shape, np.float32)
    pe = np.zeros(shape, np.float32)
    ne = np.zeros(shape, np.float32)
    ne_hw = np.zeros(shape, np.float32)
    for i in range(1, L):
        for sgn, area in _segments(tw[i - 1], tw[i], dz[i]):
            pos = (sgn > 0) & (area > 0)
            neg = (sgn < 0) & (area > 0)
            surfw += np.where(in_run & pos, area, 0.0)
            warm_aloft = (~in_run) & pos
            pe += np.where(warm_aloft, area, 0.0)
            ne_hw = np.where(warm_aloft, ne, ne_hw)
            in_run = in_run & ~neg
            ne += np.where(neg, area, 0.0)
    return dict(surfw=surfw, pe=pe, ne_hw=ne_hw)


def prob_ice(t, rh, dz, rh_min=75.0, min_depth=1000.0, max_gap=1500.0):
    """Probability (0-100) that ice nuclei are active, after Birk et al. (2021).

    A saturated layer (RH w.r.t. ice > 75 %) at least 1 km deep can produce precipitation; the coldest temperature in it sets the probability.  A dry
    gap deeper than 1.5 km cuts the column off, so cloud above it is ignored.
    """
    L = t.shape[0]
    shape = t.shape[1:]
    rhi = rh_ice(t, rh)
    run_depth = np.zeros(shape, np.float32)
    run_min = np.full(shape, np.inf, np.float32)
    gap = np.zeros(shape, np.float32)
    seen = np.zeros(shape, bool)
    connected = np.ones(shape, bool)
    best = np.full(shape, np.inf, np.float32)
    for i in range(L):
        sat = rhi[i] >= rh_min
        d = dz[i]
        ending = (~sat) & (run_depth > 0)
        good = ending & (run_depth >= min_depth) & connected
        best = np.where(good, np.minimum(best, run_min), best)
        seen |= ending
        run_depth = np.where(sat, run_depth + d, 0.0)
        run_min = np.where(sat, np.minimum(run_min, t[i]), np.inf)
        gap = np.where(sat, 0.0, np.where(seen, gap + d, 0.0))
        connected &= ~(gap > max_gap)
    good = (run_depth >= min_depth) & connected
    best = np.where(good, np.minimum(best, run_min), best)
    tc = np.where(np.isfinite(best), best, 0.0)
    mid = -0.065 * tc ** 4 - 3.1544 * tc ** 3 - 56.414 * tc ** 2 - 449.6 * tc - 1308.0
    pi = np.where(tc <= -15.0, 100.0, np.where(tc >= -7.0, 0.0, mid))
    pi = np.where(np.isfinite(best), pi, 0.0)
    return np.clip(pi, 0.0, 100.0).astype(np.float32)


def bourgouin(prof, ice=None):
    """Revised Bourgouin (Birk et al. 2021) wet-bulb precipitation-type probabilities (%) plus the melting/refreezing energies (J/kg)."""
    tw, dz = prof["tw"], prof["dz"]
    en = melt_refreeze(tw, dz)
    metw = (en["surfw"] + en["pe"]) * ENERGY
    retw = en["ne_hw"] * ENERGY
    if ice is None:
        ice = prob_ice(prof["t"], prof["rh"], dz)
    fz_i = np.clip(-2.21 * retw + 0.2 * metw + 458.0, 0.0, 100.0)
    fz_i = np.where(metw < 5.0, fz_i * 0.2 * metw, fz_i)
    pl_i = np.where(metw > 0, np.clip(2.3 * retw - 42.0 * np.log(metw + 1.0) + 3.0, 0.0, 100.0), 0.0)
    sn_i = np.clip(1540.0 * np.exp(-0.29 * metw), 0.0, 100.0)
    fz = np.clip((100.0 - ice) + ice / 100.0 * fz_i, 0.0, 100.0)
    sfc_cold = tw[0] <= 0.0
    out = dict(
        rb_sn=ice / 100.0 * sn_i,
        rb_pl=ice / 100.0 * pl_i,
        rb_zr=np.where(sfc_cold, fz, 0.0),
        rb_ra=np.where(sfc_cold, 0.0, fz),
        metw=metw, retw=retw, ice=ice,
    )
    return {k: v.astype(np.float32) for k, v in out.items()}
