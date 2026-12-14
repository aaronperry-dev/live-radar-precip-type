import os, sys
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import build, classify as cl, config as C, ingest as ig          # noqa: E402

LEV = C.LEVELS


def column(temp_of_height, t2, rh=95.0, **rtma):
    """One saturated-ish column: temperature as a function of height above ground (m), ground at 1000 hPa."""
    p = np.array(LEV, float)
    z = 8000 * np.log(1000 / p)
    t = np.array([temp_of_height(h) for h in z], np.float32)[:, None]
    one = lambda v: np.array([v], np.float32)
    return cl.column_probs(LEV, t, np.full_like(t, rh), one(1000), one(0), one(t2), one(t2 - 0.5), **rtma)


def top(r):
    return int(r["p"][0].argmax())


def test_cold_column_is_snow():
    assert top(column(lambda h: -6 - 0.004 * h, -6)) == cl.SN


def test_warm_column_is_rain():
    assert top(column(lambda h: 12 - 0.0065 * h, 12)) == cl.RA


def test_warm_nose_over_cold_surface_is_freezing_rain():
    prof = lambda h: -2 if h < 400 else 4 if h < 2000 else -5 - 0.006 * (h - 2000)
    assert top(column(prof, -2)) == cl.ZR


def test_deep_cold_layer_under_warm_nose_is_sleet():
    prof = lambda h: -8 if h < 1300 else 2 if h < 2100 else -10
    assert top(column(prof, -8)) == cl.PL


def test_rtma_correction_changes_the_surface():
    one = lambda v: np.array([v], np.float32)
    r = column(lambda h: 2 - 0.0065 * h, 2, zobs=one(0), tobs=one(-3), tdobs=one(-4))
    assert r["tw_sfc"][0] < 0


def run(dbz=30, bg=(0, 1, 0, 0), tw=1.0, metw=5.0, twmax=2.0, bb=np.nan, rqi=1.0, cc=False, ctt=np.nan):
    a = lambda v: np.array([v], np.float32)
    return cl.classify(a(dbz), np.array([bg], np.float32), a(tw), a(metw), a(twmax), a(bb), a(rqi), np.array([cc]), a(ctt))


def test_bright_band_only_takes_from_snow():
    p, f = run(bb=900, cc=True)
    assert p[0, cl.RA] > 0.6 and f[0] & cl.F_BRIGHTBAND
    p, _ = run(bg=(1, 0, 0, 0), bb=900, cc=True)
    assert p[0, cl.RA] == 1


def test_warm_surface_forces_rain_and_blocks_freezing_rain():
    assert run(tw=4)[0][0, cl.RA] == 1
    assert run(bg=(0, 0, 0, 1), tw=1.5)[0][0, cl.RA] == 1


def test_cold_surface_turns_rain_to_freezing_rain():
    assert run(bg=(1, 0, 0, 0), tw=-3)[0][0, cl.ZR] == 1


def test_warm_cloud_top_gives_freezing_drizzle_for_weak_echo():
    p, f = run(dbz=15, tw=-2, metw=0, twmax=-2, ctt=-3)
    assert p[0].argmax() == cl.ZR and f[0] & cl.F_WARMTOP


def test_blend_skips_missing_members():
    a = np.array([[0, 1, 0, 0]], np.float32)
    out = cl.blend(dict(hrrr_bourgouin=a, rrfs_bourgouin=np.zeros((1, 4), np.float32)))
    assert np.allclose(out, a)


def test_nearby_report_nudges_and_distant_one_does_not():
    p = np.array([[1, 0, 0, 0], [1, 0, 0, 0]], np.float32)
    lat, lon, zs = np.array([44.0, 40.0]), np.array([-71.0, -100.0]), np.zeros(2)
    ob = dict(lat=44.01, lon=-71.0, age=2, kind="metar", p=(0, 0, 0, 1), z=0.0)
    out, f = cl.nudge(p, np.zeros(2, np.uint8), lat, lon, zs, [ob])
    assert out[0].argmax() == cl.ZR and out[1].argmax() == cl.RA and f[0] & cl.F_OBS and not f[1]


def test_wx_and_mping_parsing():
    assert ig.wx_probs("-SN BR") == (0, 1, 0, 0)
    assert ig.wx_probs("FZRA PL") == (0, 0, 0.5, 0.5)
    assert ig.wx_probs("-FZDZ") == (0, 0, 0, 1)
    assert ig.wx_probs("UP BR") is None and ig.wx_probs("VCSH") is None and ig.wx_probs("BLSN") is None
    assert ig.mping_probs("Mixed Rain and Snow") == (0.5, 0.5, 0, 0)
    assert ig.mping_probs("Freezing Drizzle") == (0, 0, 0, 1)
    assert ig.mping_probs("Ice Pellets/Sleet") == (0, 0, 1, 0)


def test_metar_csv():
    text = ("No errors\nNo warnings\n2 results\n"
            "raw_text,station_id,observation_time,latitude,longitude,temp_c,wx_string,elevation_m\n"
            "x,KIZG,2026-12-14T18:35:00Z,43.99,-70.95,-1,-FZRA BR,138\n"
            "x,KPWM,2026-12-14T16:00:00Z,43.64,-70.3,2,RA,23\n")
    out = ig.parse_metar_csv(text, datetime(2026, 12, 14, 18, 40, tzinfo=timezone.utc))
    assert len(out) == 1 and out[0]["p"] == (0, 0, 0, 1) and out[0]["age"] == 5


def test_loop_never_rebuilds_older_than_a_full_loop():
    t = [datetime(2026, 12, 14, 18, m, tzinfo=timezone.utc) for m in range(0, 60, 2)]
    assert len(build.targets(t, [], 6)) == 6
    have = [datetime(2026, 12, 14, 18, 58 - 4 * k, tzinfo=timezone.utc) for k in range(12)]
    assert build.targets(t, have, 6) == []


def test_encode_round_trip():
    planes = build.encode(np.array([10]), np.array([20]), np.array([33.0]), np.array([[0.1, 0.7, 0.2, 0.0]]), np.array([4]), np.array([-1.5]))
    assert planes[0, 10, 20] == 33 and planes[1, 10, 20] & 3 == cl.SN and (planes[1, 10, 20] >> 2) & 3 == cl.PL
    assert planes[2, 10, 20] == 70 and planes[4, 10, 20] / 2 - 50 == -1.5
