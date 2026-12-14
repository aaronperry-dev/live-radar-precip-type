import os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import classify as cl, config as C, detail as dt          # noqa: E402


def code(p, tw=-5.0, lapse=5.0, drizzle=False, moist=True, **kw):
    a = lambda v: np.array([v])
    kw = {k: a(v) for k, v in kw.items()}
    return int(dt.detail(np.array([p], float), a(tw), a(lapse), a(drizzle), a(moist), **kw)[0])


def test_four_classes_map_to_their_names():
    assert [code([1, 0, 0, 0], tw=5), code([0, 1, 0, 0]), code([0, 0, 1, 0]), code([0, 0, 0, 1])] == [dt.RAIN, dt.SNOW, dt.SLEET, dt.FZRA]


def test_wet_snow_near_freezing_and_pellets_when_convective():
    assert code([0, 1, 0, 0], tw=0.3) == dt.WET_SNOW
    assert code([0, 1, 0, 0], tw=-1, lapse=9) == dt.PELLETS
    assert code([0, 1, 0, 0], tw=-1, lapse=9, moist=False) == dt.SNOW
    assert code([0, 1, 0, 0], tw=-1, lapse=9, dbz=12) == dt.SNOW


def test_drizzle_needs_a_weak_echo():
    assert code([0, 0, 0, 1], drizzle=True, dbz=12) == dt.FZDZ
    assert code([0, 0, 0, 1], drizzle=True, dbz=30) == dt.FZRA
    assert code([1, 0, 0, 0], tw=4, warm_top=True, dbz=15) == dt.DRIZZLE


def test_mixes():
    assert code([0.55, 0.45, 0, 0], tw=1) == dt.RASN
    assert code([0, 0, 0.45, 0.55]) == dt.ZRPL
    assert code([0, 0.55, 0.45, 0]) == dt.SNPL
    assert code([0, 0, 0, 0]) == 0


def column(temp_of_height, rh_of_height, deep=False, dep=1.0):
    p = np.array(C.LEVELS, float)
    z = 8000 * np.log(1000 / p)
    t = np.array([temp_of_height(h) for h in z], np.float32)[:, None]
    rh = np.array([rh_of_height(h) for h in z], np.float32)[:, None]
    one = lambda v: np.array([v], np.float32)
    return cl.column_probs(C.LEVELS, t, rh, one(1000), one(0), one(temp_of_height(0)), one(temp_of_height(0) - dep), deep=deep)


def test_dry_cold_column_is_not_freezing_rain():
    r = column(lambda h: -8 - 0.005 * h, lambda h: 40.0, dep=12.0)
    assert r["dry"][0] and r["p"][0].argmax() == cl.SN


def test_shallow_warm_topped_cloud_is_liquid_drizzle_regime():
    for deep in (False, True):
        r = column(lambda h: -3 - 0.001 * h, lambda h: 98.0 if h < 1200 else 20.0, deep=deep)
        assert r["drizzle"][0] and r["p"][0].argmax() == cl.ZR


def test_ice_cloud_aloft_rules_out_drizzle():
    # moist and mild near the ground, ice-saturated (but under 90 % against water) near -20 degC aloft
    r = column(lambda h: -2 - 0.0045 * h, lambda h: 98.0 if h < 1000 else 82.0 if 3500 < h < 4500 else 30.0)
    assert not r["drizzle"][0]


def test_freezing_level_and_growth_zone():
    r = column(lambda h: 6 - 0.0065 * h, lambda h: 100.0)
    assert 500 < r["frz"][0] < 1100          # wet-bulb zero just below the 923 m dry-bulb zero in saturated air
    assert 800 < r["dgz"][0] < 1200          # 6 K at 6.5 K/km is about 920 m
    assert abs(r["lapse"][0] - 6.5) < 0.3


def test_isolines_sit_where_the_field_crosses_28_and_32():
    lat = 45.0 - np.arange(101) * 0.05                                  # 45 N down to 40 N
    field = np.repeat((42.5 - lat)[:, None], 120, axis=1)               # +2.5 degC at 40 N, -2.5 at 45 N
    for key in ("tw", "warm"):
        out = dt.isolines(field, key, 45.0, -100.0, 0.05)
        for detail in ("coarse", "fine"):
            for label, level in dt.ISOLINES[key].items():
                (line,) = out[detail][label]
                lats = np.array(line[1::2])
                assert np.all(np.abs(lats - (40.0 + 2.5 - level)) < 0.03)


def test_isolines_for_the_other_grids_use_their_own_levels():
    field = np.repeat(np.linspace(5.0, 25.0, 101)[:, None], 80, axis=1)          # a snow ratio rising southward
    out = dt.isolines(field, "slr", 45.0, -100.0, 0.05)
    assert list(out["fine"]) == ["10", "15", "20"]
    assert all(len(lines) == 1 for lines in out["fine"].values())
    assert out["fine"]["10"][0][1] > out["fine"]["15"][0][1] > out["fine"]["20"][0][1]


def test_isolines_skip_missing_data():
    field = np.full((40, 40), np.nan)
    for key in dt.ISOLINES:
        assert all(not lines for level in dt.isolines(field, key, 45.0, -100.0, 0.05).values() for lines in level.values())
