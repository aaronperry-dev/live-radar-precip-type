#!/usr/bin/env python3
"""Build the site data: one precipitation-type frame per radar time, written to <out>/frames plus <out>/manifest.json.

    python build.py --out site/data                      newest frame(s), from scratch
    python build.py --out site/data --from-live URL      keep the deployed site's frames and add what is new
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

import classify as cl
import config as C
import ingest as ig
import rate as rt

UTC = timezone.utc
REFL = "2D/MergedBaseReflectivityQC"
BLOCK = 250_000          # echo cells classified at a time, to bound memory


def log(*a):
    print(*a, flush=True)


def guard(sources, name, fn):
    """Run an optional input; a failure is recorded and the frame is built without it."""
    try:
        label, value = fn()
        sources[name] = label or "unavailable"
        return value
    except Exception as e:                                   # noqa: BLE001
        log(f"  {name} unavailable: {type(e).__name__}: {e}")
        sources[name] = "unavailable"
        return None


class Inputs:
    def __init__(self):
        self.mrms, self.rtma, self.goes = ig.Mrms(), ig.Rtma(), ig.Goes()
        self.hrrr, self.rrfs = ig.Model("hrrr"), ig.Model("rrfs")
        self._metar = None


def build_frame(inp: Inputs, when):
    """(planes, meta) for the radar mosaic nearest `when`."""
    src = {}
    t_radar, refl = inp.mrms.read(REFL, when, max_min=8)
    if refl is None:
        raise FileNotFoundError(f"no reflectivity near {when:%H%M}Z")
    dbz_full = refl.reshape(C.NY, 2, C.NX, 2).max(axis=(1, 3))
    del refl
    src["MRMS base reflectivity"] = f"{t_radar:%H%M}Z"
    jj, ii = np.nonzero(dbz_full >= C.MIN_DBZ)
    n = len(jj)
    dbz = dbz_full[jj, ii]
    lat = (C.LAT0 - jj * C.DD).astype(np.float64)
    lon = (C.LON0 + ii * C.DD).astype(np.float64)
    log(f"  radar {t_radar:%H:%M:%S}Z: {n} echo cells")

    def grid_at(name, path, label, max_min=15):
        def run():
            t, v = inp.mrms.pooled(path, t_radar, max_min)
            return (None, None) if v is None else (f"{t:%H%M}Z", v[jj, ii])
        out = guard(src, label, run)
        return np.full(n, np.nan, np.float32) if out is None else out

    bb_bot = grid_at("bb", "2D/BrightBandBottomHeight", "MRMS bright band")
    bb_bot = np.where(bb_bot > 0, bb_bot, np.nan)
    rqi = grid_at("rqi", "2D/RadarQualityIndex", "MRMS radar quality")
    cc = [grid_at("cc", f"3DRhoHV/MergedRhoHV_{h / 1000:05.2f}", f"MRMS CC {h / 1000:g} km") for h in C.CC_HEIGHTS_M]

    ctt = guard(src, "GOES cloud-top temperature", lambda: inp.goes.at(t_radar, lat, lon))
    ctt = np.full(n, np.nan, np.float32) if ctt is None else ctt

    def rtma():
        label, z, t, td, w = inp.rtma.at(t_radar, lat, lon)
        return label, None if label is None else (z, t, td, w)
    *obs_sfc, wind = guard(src, "RTMA surface analysis", rtma) or (None, None, None, None)

    mrms_rate = grid_at("rate", "2D/PrecipRate", "MRMS precipitation rate", 8) / 25.4          # in/h

    def snow_flag():
        t, v = inp.mrms.read("2D/PrecipFlag", t_radar, max_min=8)
        if v is None:
            return None, None
        return f"{t:%H%M}Z", (v.reshape(C.NY, 2, C.NX, 2) == 3).any(axis=(1, 3))[jj, ii]
    mrms_snow = guard(src, "MRMS precipitation flag", snow_flag)
    mrms_snow = np.zeros(n, bool) if mrms_snow is None else mrms_snow

    cols = {}
    for name, model, label in (("hrrr", inp.hrrr, "HRRR"), ("rrfs", inp.rrfs, "RRFS")):
        def run(model=model):
            c, lab = model.columns(t_radar, lat, lon)
            return lab, c
        cols[name] = guard(src, label, run)
    if cols["hrrr"] is None and cols["rrfs"] is None:
        raise RuntimeError("neither HRRR nor RRFS is available")

    probs = np.zeros((n, 4), np.float32)
    flags = np.zeros(n, np.uint8)
    tw, zs, tmax = (np.zeros(n, np.float32) for _ in range(3))
    for a in range(0, n, BLOCK):
        s = slice(a, a + BLOCK)
        members, res = {}, {}
        for name, c in cols.items():
            if c is None:
                continue
            r = cl.column_probs(C.LEVELS, c["t"][:, s], c["rh"][:, s], c["ps"][s], c["zs"][s], c["t2"][s], c["td2"][s],
                                *(None if v is None else v[s] for v in obs_sfc))
            ok = c["valid"][s]
            r["p"][~ok] = 0
            res[name] = (r, ok, c["zs"][s])
            members[f"{name}_bourgouin"] = r["p"]
            if c["micro"] is not None:
                members[f"{name}_micro"] = c["micro"][s]
        bg = cl.blend(members)

        def mean(get):
            tot = cnt = 0
            for r, ok, z in res.values():
                tot = tot + np.where(ok, get(r, z), 0)
                cnt = cnt + ok
            return (tot / np.maximum(cnt, 1)).astype(np.float32), cnt > 0

        tw_b, have = mean(lambda r, z: r["tw_sfc"])
        metw, _ = mean(lambda r, z: r["metw"])
        twmax, _ = mean(lambda r, z: r["twmax"])
        zs_b, _ = mean(lambda r, z: z)
        tmax[s], _ = mean(lambda r, z: r["tmax"])
        if obs_sfc[0] is not None:
            zs_b = np.where(np.isfinite(obs_sfc[0][s]), obs_sfc[0][s], zs_b)

        d = dbz[s]
        cc_melt = np.zeros(len(d), bool)
        for h, v in zip(C.CC_HEIGHTS_M, cc):
            cc_melt |= (v[s] >= C.CC_LO) & (v[s] <= C.CC_HI) & (d >= C.CC_MIN_DBZ) & (h > zs_b + 150)
        cc_melt &= twmax > -1.0
        p, f = cl.classify(d, bg, tw_b, metw, twmax, bb_bot[s], rqi[s], cc_melt, ctt[s])
        p[~have] = 0
        probs[s], flags[s], tw[s], zs[s] = p, f, tw_b, zs_b

    # surface reports
    obs = []

    def metar():
        if inp._metar is None:
            inp._metar = ig.metars(t_radar)
        o = ig.parse_metar_csv(inp._metar, t_radar)
        obs.extend(o)
        return f"{len(o)} with precipitation", True
    guard(src, "METAR", metar)

    token = os.environ.get("MPING_TOKEN", "").strip()
    if token:
        def mp():
            o = ig.mping(t_radar, token)
            obs.extend(o)
            return f"{len(o)} reports", True
        guard(src, "mPING", mp)
    else:
        src["mPING"] = "no API token set"
    probs, flags = cl.nudge(probs, flags, lat, lon, zs, obs)

    wind_kt = np.full(n, C.DEFAULT_WIND_KT, np.float32)
    if wind is not None:
        wind_kt = np.where(np.isfinite(wind), wind * rt.MS_TO_KT, wind_kt)
    amount = rt.hourly(probs.argmax(axis=1), mrms_rate, dbz, mrms_snow, tmax, tw, wind_kt)

    return encode(jj, ii, dbz, probs, amount), dict(time=f"{t_radar:%Y-%m-%dT%H:%M:%SZ}", sources=src, cells=int(n))


def encode(jj, ii, dbz, probs, amount):
    """Four uint8 planes on the output grid: dBZ, type, its probability (%), and the hourly amount (log code, see rate.py)."""
    planes = np.zeros((4, C.NY, C.NX), np.uint8)
    have = probs.sum(axis=1) > 0
    jj, ii, dbz, probs, amount = jj[have], ii[have], dbz[have], probs[have], amount[have]
    top = probs.argmax(axis=1)
    planes[0, jj, ii] = np.clip(np.rint(dbz), 1, 99)
    planes[1, jj, ii] = top
    planes[2, jj, ii] = np.rint(100 * probs[np.arange(len(top)), top])
    planes[3, jj, ii] = rt.encode(amount)
    return planes


def frame_name(iso):
    return f"frames/{iso[:10].replace('-', '')}-{iso[11:19].replace(':', '')}-v2.bin.gz"          # the suffix changes with the layout


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def carry_over(url, out):
    """Frames of the deployed site that are still usable."""
    r = ig.get(url.rstrip("/") + "/data/manifest.json", params={"t": int(datetime.now().timestamp())})
    if r is None:
        return []
    man = r.json()
    if man.get("grid") != grid_meta():
        return []
    keep = []
    for f in man["frames"][-C.MAX_FRAMES:]:
        blob = ig.get(f"{url.rstrip('/')}/data/{f['file']}")
        if blob is None:
            continue
        with open(os.path.join(out, f["file"]), "wb") as fh:
            fh.write(blob.content)
        keep.append(f)
    return keep


def grid_meta():
    return dict(ny=C.NY, nx=C.NX, lat0=C.LAT0, lon0=C.LON0, dd=C.DD, planes=4)          # frames of another layout are not reused


def targets(available, have, limit):
    """Radar times to build: the newest, then every FRAME_MINUTES back, skipping ones already built."""
    newest = available[-1]
    want = []
    oldest = sorted(have)[-C.MAX_FRAMES] if len(have) >= C.MAX_FRAMES else None          # the loop is full: nothing older
    floor = newest.replace(minute=newest.minute - newest.minute % C.FRAME_MINUTES, second=0, microsecond=0)
    for t in [newest] + [floor - timedelta(minutes=C.FRAME_MINUTES * k) for k in range(C.MAX_FRAMES)]:
        if len(want) >= limit:
            break
        if oldest and t < oldest:
            continue
        if all(abs((t - h).total_seconds()) >= C.FRAME_MINUTES * 30 for h in have + want):
            want.append(t)
    return sorted(want)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site/data")
    ap.add_argument("--from-live", default=None)
    ap.add_argument("--frames", type=int, default=C.BACKFILL, help="most frames to add")
    args = ap.parse_args(argv)
    os.makedirs(os.path.join(args.out, "frames"), exist_ok=True)

    frames = []
    if args.from_live:
        try:
            frames = carry_over(args.from_live, args.out)
        except Exception as e:                               # noqa: BLE001
            log(f"could not reuse the deployed site: {e}")
    inp = Inputs()
    listing = inp.mrms.files(REFL)
    if not listing:
        log("MRMS listing is empty")
        return 1
    built = 0
    for when in targets([t for t, _ in listing], [parse_time(f["time"]) for f in frames], args.frames):
        log(f"frame {when:%H:%M}Z")
        try:
            planes, meta = build_frame(inp, when)
        except Exception as e:                               # noqa: BLE001
            log(f"  skipped: {type(e).__name__}: {e}")
            continue
        meta["file"] = frame_name(meta["time"])
        with open(os.path.join(args.out, meta["file"]), "wb") as fh:
            fh.write(gzip.compress(planes.tobytes(), 6))
        log(f"  wrote {meta['file']} ({os.path.getsize(os.path.join(args.out, meta['file'])) / 1e3:.0f} kB); {meta['sources']}")
        frames = [f for f in frames if f["time"] != meta["time"]] + [meta]
        built += 1

    frames.sort(key=lambda f: f["time"])
    frames = frames[-C.MAX_FRAMES:]
    for name in os.listdir(os.path.join(args.out, "frames")):
        if f"frames/{name}" not in {f["file"] for f in frames}:
            os.remove(os.path.join(args.out, "frames", name))
    with open(os.path.join(args.out, "manifest.json"), "w") as fh:
        json.dump(dict(updated=f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}", grid=grid_meta(), frames=frames), fh, separators=(",", ":"))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as fh:
            fh.write(f"built={'true' if built else 'false'}\n")
    return 0 if frames else 1


if __name__ == "__main__":
    sys.exit(main())
