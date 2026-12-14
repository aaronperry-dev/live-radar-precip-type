"""Finer winter precipitation types, refined from the four-class probabilities.  Rules of thumb, not a verified scheme.  No I/O."""
from __future__ import annotations

import numpy as np
from contourpy import contour_generator
from scipy.ndimage import gaussian_filter

import config as C

# code 0 means no data; app.js holds the same order with the colors
NAMES = (None, "Rain", "Drizzle", "Freezing drizzle", "Freezing rain", "Sleet", "Snow", "Wet snow", "Snow pellets", "Rain/snow mix",
         "Freezing rain/sleet mix", "Snow/sleet mix")
RAIN, DRIZZLE, FZDZ, FZRA, SLEET, SNOW, WET_SNOW, PELLETS, RASN, ZRPL, SNPL = range(1, 12)


def detail(probs, tw_sfc, lapse, drizzle, moist, dbz=None, warm_top=None):
    """Code for each point.  probs (N,4) rain, snow, sleet, freezing rain.

    With dbz (radar echoes) drizzle needs a weak echo, and either a shallow-warm-cloud column or a warm satellite cloud top; pellets need dbz too.
    Without it (the environment grid) the column alone decides.
    """
    probs = np.asarray(probs)
    ra, sn, pl, zr = probs[:, 0], probs[:, 1], probs[:, 2], probs[:, 3]
    code = np.array([RAIN, SNOW, SLEET, FZRA], np.uint8)[probs.argmax(axis=1)]

    liquid = np.asarray(drizzle, bool)
    if warm_top is not None:
        liquid = liquid | np.asarray(warm_top, bool)
    if dbz is not None:
        liquid = liquid & (np.asarray(dbz) < C.DRIZZLE_DBZ)
    code[liquid & (code == RAIN)] = DRIZZLE
    code[liquid & (code == FZRA)] = FZDZ

    snow = code == SNOW
    code[snow & (tw_sfc >= C.WET_SNOW_TW)] = WET_SNOW
    convective = (lapse >= C.PELLET_LAPSE) & (tw_sfc > -6.0) & (tw_sfc < 3.0) & np.asarray(moist, bool)
    if dbz is not None:
        convective = convective & (np.asarray(dbz) >= C.PELLET_DBZ)
    code[snow & convective] = PELLETS

    m = C.MIX_PROB
    code[(ra >= m) & (sn >= m)] = RASN
    code[(zr >= m) & (pl >= m)] = ZRPL
    code[(sn >= m) & (pl >= m)] = SNPL
    code[probs.sum(axis=1) <= 0] = 0
    return code


# environment grid planes after the type code: value -> byte is round((value - offset) / step) + 1, and 0 means no data
ENV_PLANES = (("tw", -40.0, 0.5),          # surface wet-bulb, degF (in degF so 28 and 32 fall exactly on steps)
              ("warm", -35.0, 0.25),        # warmest wet-bulb aloft, degC
              ("slr", 0.0, 0.25),          # Kuchera snow-to-liquid ratio
              ("dgz", 0.0, 100.0),         # snow growth zone depth, ft
              ("snowlevel", -500.0, 100.0))          # highest wet-bulb 0 degC (the ground where all colder), ft above sea level


def pack(v, offset, step, have):
    code = np.clip(np.rint((np.nan_to_num(v) - offset) / step) + 1, 1, 255)
    return np.where(have & np.isfinite(v), code, 0).astype(np.uint8)


# contour lines: field -> {label: level}, in the units the field arrives in (wet-bulbs degC with degF labels, ratio, feet)
ISOLINES = {"tw": {"32": 0.0, "28": -20.0 / 9.0},
            "warm": {"32": 0.0, "28": -20.0 / 9.0},
            "slr": {"10": 10.0, "15": 15.0, "20": 20.0},
            "snowlevel": {"1000": 1000.0, "2000": 2000.0, "4000": 4000.0},
            "dgz": {"2000": 2000.0, "4000": 4000.0}}
ISO_EXTRA_SMOOTHING = {"slr": 1.5, "snowlevel": 1.5, "dgz": 1.8}          # noisier fields than the wet-bulbs
# level of detail -> (Gaussian smoothing in grid cells, fewest vertices a line needs); "coarse" is drawn when zoomed out
ISO_DETAIL = {"coarse": (1.6, 30), "fine": (0.7, 8)}


def smooth(field, sigma):
    """Gaussian smoothing that ignores NaN (no data) and keeps it NaN."""
    have = np.isfinite(field)
    total = gaussian_filter(np.where(have, field, 0.0), sigma)
    weight = gaussian_filter(have.astype(np.float32), sigma)
    return np.where(have, total / np.maximum(weight, 1e-6), np.nan)


def isolines(field, key, lat0, lon0, dd):
    """{detail: {label: [[lon, lat, lon, lat, ...], ...]}} for one field of ISOLINES on a grid (ny, nx) whose row 0 is north."""
    out = {}
    for name, (sigma, fewest) in ISO_DETAIL.items():
        gen = contour_generator(z=np.ma.masked_invalid(smooth(field, sigma * ISO_EXTRA_SMOOTHING.get(key, 1.0))))
        out[name] = {}
        for label, level in ISOLINES[key].items():
            lines = []
            for v in gen.lines(level):
                if len(v) >= fewest:
                    xy = np.column_stack([lon0 + v[:, 0] * dd, lat0 - v[:, 1] * dd])
                    lines.append(np.round(xy, 3).ravel().tolist())
            out[name][label] = lines
    return out
