import os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config as C, rate as rt          # noqa: E402


def one(top, liq, dbz=25.0, snow_flag=False, tmax=-5.0, tw=-2.0, wind=5.0):
    a = lambda v: np.array([v])
    return float(rt.hourly(a(top), a(liq), a(dbz), a(snow_flag), a(tmax), a(tw), a(wind))[0])


def test_rain_is_the_mrms_liquid_rate():
    assert abs(one(0, 1.25) - 1.25) < 1e-6


def test_snow_depth_uses_kuchera_ratio():
    # warmest temperature exactly 271.16 K gives 12:1
    assert abs(one(1, 0.1, snow_flag=True, tmax=271.16 - 273.15) - 1.2) < 1e-4


def test_snow_liquid_is_recomputed_when_mrms_rated_rain():
    z = 10 ** 2.5
    assert abs(one(1, 0.02, dbz=25, tmax=271.16 - 273.15) - 12 * (z / 75) ** 0.5 / 25.4) < 1e-4


def test_no_mrms_precipitation_means_no_amount():
    for top in range(4):
        assert one(top, np.nan) == 0 and one(top, 0.0) == 0 and one(top, -3.0) == 0


def test_fram_light_wind_cold():
    # P = 0.1 in/h, Tw = -2 C, 5 kt: 0.79 * ILR_P + 0.20 * ILR_Tw + 0.01 * ILR_V
    ilr = 0.79 * 0.1395 * 0.1 ** -0.541 + 0.20 * 0.976 + 0.01 * (0.035 + 0.0135 + 0.7574)
    assert abs(one(3, 0.1) - 0.1 * ilr) < 1e-3


def test_fram_accretes_less_efficiently_in_heavy_rain_and_stays_bounded():
    assert one(3, 0.5) / 0.5 < one(3, 0.05) / 0.05
    assert one(3, 0.001, tw=-25) <= 0.001 / 0.917 + 1e-9


def test_byte_code_round_trip():
    v = np.array([0, 0.0005, 0.01, 0.25, 1.0, 4.0, 50.0])
    c = rt.encode(v)
    back = np.where(c > 0, C.RATE_MIN * np.exp((c.astype(float) - 1) / 254 * np.log(C.RATE_MAX / C.RATE_MIN)), 0)
    assert c[0] == c[1] == 0 and c[-1] == 255
    assert np.all(np.abs(back[2:-1] / v[2:-1] - 1) < 0.02)
