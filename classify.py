"""Precipitation type at radar echo cells: weighted model blend, radar and satellite adjustments, a physical decision tree, then surface reports.

Everything works on 1-D arrays (one entry per echo cell).  Probabilities are (N, 4) arrays in the order rain, snow, sleet, freezing rain.
No I/O here, so it can be tested offline.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

import config as C
import thermo as th

RA, SN, PL, ZR = 0, 1, 2, 3
# rule flags, also shown in the page's hover box
F_BRIGHTBAND, F_WARMTOP, F_WARM_SFC, F_COLD_COL, F_OBS = 1, 2, 4, 8, 16


def normalise(p):
    s = p.sum(axis=1, keepdims=True)
    return np.where(s > 0, p / np.maximum(s, 1e-9), 0.0).astype(np.float32)


def column_probs(p_lev, t_lev, rh_lev, psfc, zsfc, t2, td2, zobs=None, tobs=None, tdobs=None, deep=False):
    """Revised Bourgouin on model columns whose ground is replaced by the RTMA analysis.

    p_lev (nl,), descending hPa; t_lev, rh_lev (nl, N); psfc (hPa), zsfc (m), t2, td2 (degC): model surface, (N,); zobs, tobs, tdobs: RTMA, NaN where missing.
    Returns dict(p=(N,4) probabilities, metw, tw_sfc, t_sfc, twmax, tmax).
    """
    n = psfc.shape[0]
    use = np.zeros(n, bool) if tobs is None else np.isfinite(tobs) & np.isfinite(tdobs) & np.isfinite(zobs)
    zg = np.where(use, zobs if zobs is not None else zsfc, zsfc).astype(np.float32)
    ps = (psfc * np.exp(-(zg - zsfc) / 8200.0)).astype(np.float32)
    lapse = -0.0065 * (zg - zsfc)
    ts = np.where(use, tobs if tobs is not None else t2, t2).astype(np.float32)
    tds = np.where(use, tdobs if tdobs is not None else td2, td2).astype(np.float32)
    dt = np.where(use, ts - (t2 + lapse), 0.0)
    dtd = np.where(use, tds - (td2 + lapse), 0.0)
    rhs = np.clip(100.0 * th.es_water(tds) / th.es_water(ts), 1, 100).astype(np.float32)

    pl = np.asarray(p_lev, np.float32)[:, None]
    above = pl < ps[None] - 1.0
    w = np.where(above, np.clip(1.0 - (ps[None] - pl) / C.RTMA_DEPTH_HPA, 0.0, 1.0), 0.0)
    tl = t_lev + w * dt[None]
    tdl = dewpoint(t_lev, rh_lev) + w * dtd[None]
    rl = np.where(w > 0, np.clip(100.0 * th.es_water(np.minimum(tdl, tl)) / th.es_water(tl), 1, 100), rh_lev)

    p = np.concatenate([ps[None], np.where(above, pl, ps[None])]).astype(np.float32)
    t = np.concatenate([ts[None], np.where(above, tl, ts[None])]).astype(np.float32)
    rh = np.concatenate([rhs[None], np.where(above, rl, rhs[None])]).astype(np.float32)
    e = np.clip(rh, 0.5, 100) / 100.0 * th.es_water(t)
    tv = (t + th.T0) * (1.0 + 0.61 * 0.622 * e / (p - 0.378 * e))
    dz = np.zeros_like(p)
    dz[1:] = th.RD / th.G * 0.5 * (tv[:-1] + tv[1:]) * np.log(p[:-1] / p[1:])
    tw = th.wetbulb(t, rh, p)

    # ice nuclei.  A shallow saturated layer no colder than -8 degC is the drizzle regime (liquid).  Where the column has no saturated air at all but
    # precipitation is occurring (or is assumed, deep=True), a deeper cloud with ice is assumed: the unmodified scheme would call that freezing rain.
    d = diagnose(t, rh, dz, tw)
    ice = th.prob_ice(t, rh, dz)
    ice = np.where(d["drizzle"], 0.0, 100.0) if deep else np.where(d["dry"], 100.0, ice)
    b = th.bourgouin(dict(t=t, rh=rh, dz=dz, tw=tw), ice=ice.astype(np.float32))
    probs = normalise(np.stack([b["rb_ra"], b["rb_sn"], b["rb_pl"], b["rb_zr"]], axis=1))
    return dict(p=probs, metw=b["metw"], tw_sfc=tw[0], t_sfc=ts, twmax=tw.max(axis=0), tmax=t.max(axis=0), zg=zg, **d)


def diagnose(t, rh, dz, tw):
    """Winter parameters of columns (L, N) with the surface at index 0; levels below ground repeat the surface with dz = 0.

    Returns dict of (N,) arrays:
        dry      no level is saturated with respect to ice (RHi >= 75 %)
        drizzle  cloud (RHi >= 90 %) somewhere, but none colder than -8 degC
        moist    saturated (RH >= 90 %) within 3 km of the ground
        lapse    temperature lapse rate over the lowest 2 km, degC/km
        warm     warmest wet-bulb more than 300 m above ground, degC
        dgz      depth of ice-saturated air between -12 and -18 degC, m
        frz      height above ground of the highest wet-bulb 0 degC, m (0 where the whole column is below freezing)
    """
    z = np.cumsum(dz, axis=0)
    sat = rh >= 90.0
    rhi = th.rh_ice(t, rh)
    cloud = rhi >= 90.0          # against ice below freezing, so a cold ice cloud aloft is not missed
    coldest = np.where(cloud, t, np.inf).min(axis=0)
    frz = np.zeros(t.shape[1], np.float32)
    t2km = t[-1].copy()
    found = np.zeros(t.shape[1], bool)
    dgz = np.zeros(t.shape[1], np.float32)
    for i in range(1, t.shape[0]):
        a, b = tw[i - 1], tw[i]
        down = (a > 0) & (b <= 0)
        frz = np.where(down, z[i - 1] + dz[i] * a / np.where(down, a - b, 1.0), frz)
        here = (~found) & (z[i] >= 2000.0)
        f = (2000.0 - z[i - 1]) / np.where(dz[i] > 0, dz[i], 1.0)
        t2km = np.where(here, t[i - 1] + f * (t[i] - t[i - 1]), t2km)
        found |= here
        tm, rm = 0.5 * (t[i - 1] + t[i]), 0.5 * (rhi[i - 1] + rhi[i])
        dgz += np.where((tm >= -18.0) & (tm <= -12.0) & (rm >= 90.0), dz[i], 0.0)
    frz = np.where(tw[-1] > 0, z[-1], frz)
    aloft = np.where(z >= 300.0, tw, -np.inf).max(axis=0)
    return dict(dry=~(rhi >= 75.0).any(axis=0), drizzle=cloud.any(axis=0) & (coldest > -8.0), moist=(sat & (z <= 3000.0)).any(axis=0),
                lapse=((t[0] - t2km) / 2.0).astype(np.float32), warm=aloft.astype(np.float32), dgz=dgz, frz=frz.astype(np.float32))


def dewpoint(t, rh):
    x = np.log(np.clip(rh, 0.5, 100) / 100.0) + 17.67 * t / (t + 243.5)
    return (243.5 * x / (17.67 - x)).astype(np.float32)


def blend(members: dict):
    """Weighted mean of the available members {name in W_MODEL: (N,4)}; a member row that is all zero or NaN does not count."""
    acc = wsum = None
    for name, p in members.items():
        ok = np.isfinite(p).all(axis=1) & (np.nan_to_num(p).sum(axis=1) > 0)
        w = np.where(ok, C.W_MODEL[name], 0.0)[:, None]
        add = w * np.nan_to_num(p)
        acc = add if acc is None else acc + add
        wsum = w if wsum is None else wsum + w
    return normalise(acc / np.maximum(wsum, 1e-9))


def _move(p, src, frac, liquid_at_ground, cold):
    """Move the share `frac` of class src: to rain where the surface is above freezing, else to freezing rain / sleet."""
    amt = p[:, src] * frac
    p[:, src] -= amt
    p[:, RA] += np.where(liquid_at_ground, amt, 0.0)
    p[:, ZR] += np.where(cold, amt * 0.6, 0.0)
    p[:, PL] += np.where(cold, amt * 0.4, 0.0)


def classify(dbz, probs, tw_sfc, metw, twmax, bb_bot, rqi, cc_melt, ctt):
    """Apply radar and satellite adjustments and the decision tree to the blended background.

    bb_bot: bright-band bottom, m above ground (NaN = none); rqi 0..1; cc_melt bool: correlation-coefficient melting signature; ctt degC (NaN = no cloud data).
    Returns (probs (N,4), flags (N,) uint8).
    """
    p = probs.copy()
    flags = np.zeros(len(dbz), np.uint8)
    wet = tw_sfc > 0.0

    # 1. radar melting layer: it can only say that snow is melting aloft, so it only ever takes probability away from snow
    bb = np.isfinite(bb_bot) & (bb_bot >= C.BB_MIN_AGL)
    strength = np.where(cc_melt & bb, 1.0, np.where(cc_melt, 0.7, np.where(bb, C.BB_UNCONFIRMED, 0.0)))
    q = np.clip(np.nan_to_num(rqi), 0, 1)
    frac = C.BB_SHIFT * strength * q * (twmax > -1.0)          # no melting where the whole model column is well below freezing
    moved = p[:, SN] * frac
    _move(p, SN, frac, wet, ~wet)
    flags[moved > 0.02] |= F_BRIGHTBAND          # only where the radar actually changed the answer

    # 2. warm cloud tops: little ice, so weak echoes are drizzle or freezing drizzle rather than snow or sleet
    warm = np.isfinite(ctt) & (ctt > C.WARM_TOP_C) & (dbz < C.WARM_TOP_DBZ)
    for src in (SN, PL):
        amt = p[:, src] * np.where(warm, 0.7, 0.0)
        p[:, src] -= amt
        p[:, RA] += np.where(wet, amt, 0.0)
        p[:, ZR] += np.where(wet, 0.0, amt)
    flags[warm] |= F_WARMTOP

    # 3. decision tree
    hot = tw_sfc >= C.TW_RAIN
    cold_col = (~hot) & (~wet) & (metw < C.COLD_COLUMN_METW) & (~cc_melt) & (~warm)
    p[hot] = (1, 0, 0, 0)
    p[cold_col] = (0, 1, 0, 0)
    flags[hot] |= F_WARM_SFC
    flags[cold_col] |= F_COLD_COL
    no_zr = tw_sfc > C.TW_NO_ZR
    p[:, RA] += np.where(no_zr, p[:, ZR], 0.0)
    p[:, ZR] = np.where(no_zr, 0.0, p[:, ZR])
    all_zr = tw_sfc < C.TW_ALL_ZR
    p[:, ZR] += np.where(all_zr, p[:, RA], 0.0)
    p[:, RA] = np.where(all_zr, 0.0, p[:, RA])
    return normalise(p), flags


def _xyz(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return 6371.0 * np.stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)], axis=1)


def nudge(probs, flags, lat, lon, zs, obs):
    """Pull probabilities toward nearby surface reports.

    obs: list of dicts(lat, lon, age (min), kind 'metar'|'mping', p (4,), z (m, may be NaN)).  Returns (probs, flags).
    """
    if not obs or not len(lat):
        return probs, flags
    tree = cKDTree(_xyz(lat, lon))
    wsum = np.zeros(len(lat))
    wmax = np.zeros(len(lat))
    acc = np.zeros((len(lat), 4))
    for ob in obs:
        xyz = _xyz(np.array([ob["lat"]]), np.array([ob["lon"]]))[0]
        idx = np.asarray(tree.query_ball_point(xyz, C.OB_RADIUS_KM), int)
        if not len(idx):
            continue
        d = np.linalg.norm(tree.data[idx] - xyz, axis=1)
        w = C.OB_TRUST[ob["kind"]] * np.exp(-((d / C.OB_SCALE_KM) ** 2)) * np.exp(-max(ob["age"], 0) / C.OB_TAU_MIN)
        z = ob.get("z", np.nan)
        if np.isfinite(z):
            w *= np.exp(-(((zs[idx] - z) / C.OB_ZSCALE_M) ** 2))
        wsum[idx] += w
        wmax[idx] = np.maximum(wmax[idx], w)
        acc[idx] += w[:, None] * np.asarray(ob["p"])
    has = wsum > 0.02
    # one report counts by its own weight; several that agree count for more, up to OB_MAX_ALPHA
    alpha = np.where(has, np.minimum(C.OB_MAX_ALPHA, wmax + 0.25 * (wsum - wmax)), 0.0)[:, None]
    mean = acc / np.maximum(wsum, 1e-9)[:, None]
    out = normalise((1 - alpha) * probs + alpha * mean)
    flags = flags.copy()
    flags[alpha[:, 0] > 0.15] |= F_OBS
    return out, flags
