"""Hourly precipitation amount for the type shown at each echo cell.  No I/O, so it can be tested offline.

Every value is the current intensity expressed as inches per hour, not an accumulation:
    rain            liquid (MRMS surface precipitation rate)
    snow            snow depth: liquid x Kuchera snow-to-liquid ratio
    sleet           pellet depth: liquid x SLEET_RATIO
    freezing rain   ice on an elevated horizontal surface: liquid x FRAM ice-to-liquid ratio (Sanders and Barjenbruch 2016)
"""
from __future__ import annotations

import numpy as np

import config as C

MS_TO_KT = 1.94384


def kuchera_slr(tmax, lo=3.0, hi=35.0):
    """Kuchera snow-to-liquid ratio from the warmest temperature (degC) between the surface and 500 hPa (as in the HRRR+RRFS blender)."""
    tk = np.asarray(tmax, np.float64) + 273.15
    slr = np.where(tk > 271.16, 12.0 + 2.0 * (271.16 - tk), 12.0 + (271.16 - tk))
    return np.clip(slr, lo, hi).astype(np.float32)


def fram_ilr(liq_in, tw, wind_kt):
    """FRAM ice-to-liquid ratio from the liquid rate (in/h), wet-bulb (degC) and sustained wind (kt)."""
    p = np.maximum(np.asarray(liq_in, np.float64), 0.02)          # FRAM was fitted to rates of 0.02 in/h and up
    raw_tw = np.asarray(tw, np.float64)
    t = np.clip(raw_tw, -10.0, None)                              # the cubic runs away in very cold air
    v = np.maximum(np.asarray(wind_kt, np.float64), 0.0)
    ilr_p = 0.1395 * p ** -0.541
    ilr_t = -0.0071 * t ** 3 - 0.1039 * t ** 2 - 0.3904 * t + 0.5545
    ilr_v = 0.0014 * v ** 2 + 0.0027 * v + 0.7574
    ilr = np.where(raw_tw > -0.35, 0.70 * ilr_p + 0.29 * ilr_t + 0.01 * ilr_v,
                   np.where(v > 12, 0.73 * ilr_p + 0.01 * ilr_t + 0.26 * ilr_v, 0.79 * ilr_p + 0.20 * ilr_t + 0.01 * ilr_v))
    return np.clip(ilr, 0.0, 1.0 / 0.917).astype(np.float32)          # no more ice than if every drop froze


def snow_liquid(dbz):
    """Liquid-equivalent snowfall rate (in/h) from reflectivity, Z = 75 S^2 (the MRMS snow relation)."""
    z = 10.0 ** (np.minimum(np.asarray(dbz, np.float64), C.SNOW_DBZ_CAP) / 10.0)
    return (np.sqrt(z / 75.0) / 25.4).astype(np.float32)


def hourly(top, mrms_in, dbz, mrms_snow, tmax, tw, wind_kt):
    """Inches per hour for the class index `top` (rain, snow, sleet, zr).

    mrms_in: MRMS liquid rate, in/h (NaN or <= 0 means no precipitation); mrms_snow: MRMS already used its snow relation there.
    Where this page says snow but MRMS rated the cell as rain, the liquid is recomputed from reflectivity.
    """
    liq = np.where(np.nan_to_num(mrms_in) > 0, np.nan_to_num(mrms_in), 0.0).astype(np.float32)
    wet = liq > 0
    s_liq = np.where(mrms_snow, liq, snow_liquid(dbz))
    out = liq.copy()
    out = np.where(top == 1, s_liq * kuchera_slr(tmax), out)
    out = np.where(top == 2, liq * C.SLEET_RATIO, out)
    out = np.where(top == 3, liq * fram_ilr(liq, tw, wind_kt), out)
    return np.where(wet, out, 0.0).astype(np.float32)


# one byte per cell, logarithmic: 0 = nothing, 1..255 = RATE_MIN..RATE_MAX in steps of about 4 %
def encode(v):
    v = np.nan_to_num(np.asarray(v, np.float64))
    step = np.log(C.RATE_MAX / C.RATE_MIN) / 254.0
    code = 1 + np.rint(np.log(np.maximum(v, C.RATE_MIN) / C.RATE_MIN) / step)
    return np.where(v >= C.RATE_MIN, np.clip(code, 1, 255), 0).astype(np.uint8)
