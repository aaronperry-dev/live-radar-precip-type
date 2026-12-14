"""Readers for every input: MRMS, HRRR, RRFS, RTMA, GOES cloud-top temperature, METAR and mPING.  Network and decoding only."""
from __future__ import annotations

import csv
import gzip
import io
import math
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np
import requests

import config as C

UTC = timezone.utc
MRMS = "https://mrms.ncep.noaa.gov"
HRRR = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com"
RRFS = "https://noaa-rrfs-ops-pds.s3.amazonaws.com"
RTMA = "https://noaa-rtma-pds.s3.amazonaws.com"
GOES = {"east": "https://noaa-goes19.s3.amazonaws.com", "west": "https://noaa-goes18.s3.amazonaws.com"}
METAR_URL = "https://aviationweather.gov/data/cache/metars.cache.csv.gz"
MPING_URL = "https://mping.ou.edu/mping/api/v2/reports"

_session = requests.Session()
_session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=24))
_session.headers["User-Agent"] = "live-radar-precip-type (github.com/aaronperry-dev/live-radar-precip-type)"


def get(url, retries=4, **kw):
    """GET with backoff.  Returns the response, or None for 404."""
    for a in range(retries):
        try:
            r = _session.get(url, timeout=90, **kw)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r
        except requests.RequestException:
            if a == retries - 1:
                raise
            time.sleep(2 ** a)


def _grib(blob):
    import pygrib
    return pygrib.fromstring(blob)


# ------------------------------------------------------------------------------------------------ MRMS
class Mrms:
    """Lists an MRMS directory once and reads the file nearest a time."""

    def __init__(self):
        self._lists = {}

    def files(self, path):
        if path not in self._lists:
            r = get(f"{MRMS}/{path}/")
            names = re.findall(r'href="(MRMS_[^"]+?_(\d{8}-\d{6})\.grib2\.gz)"', r.text if r else "")
            self._lists[path] = sorted((datetime.strptime(t, "%Y%m%d-%H%M%S").replace(tzinfo=UTC), n) for n, t in names)
        return self._lists[path]

    def read(self, path, when, max_min=12):
        """(time, values on the output grid as float32 with NaN for missing) or (None, None)."""
        files = self.files(path)
        if not files:
            return None, None
        t, name = min(files, key=lambda f: abs((f[0] - when).total_seconds()))
        if abs((t - when).total_seconds()) > max_min * 60:
            return None, None
        r = get(f"{MRMS}/{path}/{name}")
        if r is None:
            return None, None
        g = _grib(gzip.decompress(r.content))
        v = np.ma.filled(g.values, -999.0).astype(np.float32)
        if v.shape != (2 * C.NY, 2 * C.NX):
            raise ValueError(f"unexpected MRMS grid {v.shape} in {name}")
        return t, v

    def pooled(self, path, when, max_min=12):
        """2 x 2 maximum onto the output grid; anything negative (the missing and no-coverage codes) becomes NaN."""
        t, v = self.read(path, when, max_min)
        if v is None:
            return None, None
        v = v.reshape(C.NY, 2, C.NX, 2).max(axis=(1, 3))
        v[v < 0] = np.nan
        return t, v


# ------------------------------------------------------------------------------------------------ projected grids
class Lambert:
    """Lambert conformal grid described by a GRIB message (spherical earth, tangent or secant)."""

    def __init__(self, g):
        R = 6371229.0
        p1, p2 = math.radians(g["Latin1InDegrees"]), math.radians(g["Latin2InDegrees"])
        t = lambda p: math.tan(math.pi / 4 + p / 2)
        self.n = math.sin(p1) if abs(p1 - p2) < 1e-8 else math.log(math.cos(p1) / math.cos(p2)) / math.log(t(p2) / t(p1))
        self.F = math.cos(p1) * t(p1) ** self.n / self.n
        self.R, self.lov = R, g["LoVInDegrees"]
        self.rho0 = R * self.F / t(math.radians(g["LaDInDegrees"])) ** self.n
        self.dx, self.dy = g["DxInMetres"], g["DyInMetres"]
        self.nx, self.ny = g["Nx"], g["Ny"]
        self.x0, self.y0 = self.fwd(g["latitudeOfFirstGridPointInDegrees"], g["longitudeOfFirstGridPointInDegrees"])

    def fwd(self, lat, lon):
        rho = self.R * self.F / np.tan(np.pi / 4 + np.radians(lat) / 2) ** self.n
        th = self.n * np.radians((np.asarray(lon) - self.lov + 180.0) % 360.0 - 180.0)
        return rho * np.sin(th), self.rho0 - rho * np.cos(th)

    def nearest(self, lat, lon):
        """Flat index of the nearest grid point, -1 outside the grid."""
        x, y = self.fwd(lat, lon)
        i = np.rint((x - self.x0) / self.dx).astype(np.int64)
        j = np.rint((y - self.y0) / self.dy).astype(np.int64)
        ok = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)
        return np.where(ok, j * self.nx + i, -1)


def parse_idx(text):
    rows = [dict(start=int(p[1]), var=p[3], level=p[4], ftype=p[5]) for p in (ln.split(":") for ln in text.strip().splitlines()) if len(p) >= 6]
    for a, b in zip(rows, rows[1:]):
        a["end"] = b["start"] - 1
    if rows:
        rows[-1]["end"] = ""
    return rows


def fetch_fields(url, wanted):
    """wanted: {name: (VAR, level text)}.  Byte-range downloads via the .idx file.  Returns ({name: flat float32}, Lambert)."""
    idx = get(url + ".idx")
    if idx is None:
        raise FileNotFoundError(url)
    rows = parse_idx(idx.text)
    jobs = {}
    for name, (var, level) in wanted.items():
        for r in rows:
            if r["var"] == var and r["level"] == level and ("acc" not in r["ftype"] and "ave" not in r["ftype"]):
                jobs[name] = r
                break

    def one(item):
        name, r = item
        resp = get(url, headers={"Range": f"bytes={r['start']}-{r['end']}"})
        g = _grib(resp.content)
        return name, np.ma.filled(g.values, np.nan).astype(np.float32).ravel(), g

    with ThreadPoolExecutor(10) as ex:
        out = list(ex.map(one, jobs.items()))
    if not out:
        raise FileNotFoundError(f"no wanted fields in {url}")
    return {n: v for n, v, _ in out}, Lambert(out[0][2])


# ------------------------------------------------------------------------------------------------ HRRR / RRFS
def _hrrr_url(c, fh, kind):
    return f"{HRRR}/hrrr.{c:%Y%m%d}/conus/hrrr.t{c:%H}z.wrf{kind}f{fh:02d}.grib2"


def _rrfs_url(c, fh, kind):
    stem = "prslev.3km" if kind == "prs" else "2dfld.3km"
    return f"{RRFS}/rrfs.{c:%Y%m%d}/{c:%H}/rrfs.t{c:%H}z.{stem}.f{fh:03d}.conus.grib2"


class Model:
    """Model columns valid at any time, interpolated between the two bracketing forecast hours of the newest cycle that has both."""

    def __init__(self, name):
        self.name = name
        self.url = _hrrr_url if name == "hrrr" else _rrfs_url
        self.step = 1 if name == "hrrr" else 6          # hourly cycles for HRRR; the RRFS pressure-level files come from 00/06/12/18Z
        self.cache = {}
        self.grid = None

    def cycle_for(self, when):
        h = when.replace(minute=0, second=0, microsecond=0)
        c = h - timedelta(hours=1)
        c = c.replace(hour=c.hour - c.hour % self.step)
        for _ in range(6):
            fh = int((h - c).total_seconds() // 3600)
            if all(_session.head(self.url(c, f, k) + ".idx", timeout=30).status_code == 200 for f in (fh, fh + 1) for k in ("prs", "sfc")):
                return c, fh
            c -= timedelta(hours=self.step)
        raise FileNotFoundError(f"no {self.name} cycle covers {when:%d/%HZ}")

    def hour(self, c, fh):
        if (c, fh) not in self.cache:
            prs = {}
            for p in C.LEVELS:
                prs[f"T{p}"] = ("TMP", f"{p} mb")
                prs[f"R{p}"] = ("RH", f"{p} mb")
            sfc = dict(ps=("PRES", "surface"), zs=("HGT", "surface"), t2=("TMP", "2 m above ground"), d2=("DPT", "2 m above ground"))
            if self.name == "hrrr":
                sfc.update(csnow=("CSNOW", "surface"), cicep=("CICEP", "surface"), cfrzr=("CFRZR", "surface"), crain=("CRAIN", "surface"))
            a, grid = fetch_fields(self.url(c, fh, "prs"), prs)
            b, _ = fetch_fields(self.url(c, fh, "sfc"), sfc)
            a.update(b)
            missing = [k for k in list(prs) + ["ps", "zs", "t2", "d2"] if k not in a]
            if missing:
                raise ValueError(f"{self.name} f{fh}: missing {missing[:4]}")
            self.grid = grid
            self.cache[(c, fh)] = a
        return self.cache[(c, fh)]

    def columns(self, when, lat, lon):
        """Model columns at the given points: dict(t, rh (nl, N); ps, zs, t2, td2 (N,); micro (N,4) or None; valid (N,)), plus a label."""
        c, fh = self.cycle_for(when)
        a, b = self.hour(c, fh), self.hour(c, fh + 1)
        w = float(np.clip((when - c).total_seconds() / 3600.0 - fh, 0, 1))
        k = self.grid.nearest(lat, lon)
        valid = k >= 0
        k = np.where(valid, k, 0)
        mix = lambda key: (1 - w) * a[key][k] + w * b[key][k]
        out = dict(t=np.stack([mix(f"T{p}") for p in C.LEVELS]) - 273.15, rh=np.stack([mix(f"R{p}") for p in C.LEVELS]),
                   ps=mix("ps") / 100.0, zs=mix("zs"), t2=mix("t2") - 273.15, td2=mix("d2") - 273.15, micro=None, valid=valid)
        near = b if w >= 0.5 else a
        if "crain" in near:
            v = np.stack([near[x][k] for x in ("crain", "csnow", "cicep", "cfrzr")], axis=1)
            s = v.sum(axis=1, keepdims=True)
            out["micro"] = np.where(valid[:, None] & (s > 0), v / np.maximum(s, 1), 0).astype(np.float32)
        return out, f"{c:%H}Z f{fh:02d}-{fh + 1:02d}"


# ------------------------------------------------------------------------------------------------ RTMA
class Rtma:
    def __init__(self):
        self.cache = {}

    def at(self, when, lat, lon):
        """(label, z, t, td, 10 m wind m/s) of the newest rapid-update analysis at or before `when` (up to 90 min old), or (None, ...)."""
        t = when.replace(minute=when.minute - when.minute % 15, second=0, microsecond=0)
        for _ in range(6):
            if t not in self.cache:
                url = f"{RTMA}/rtma2p5_ru.{t:%Y%m%d}/rtma2p5_ru.t{t:%H%M}z.2dvaranl_ndfd.grb2"
                try:
                    self.cache[t] = fetch_fields(url, dict(z=("HGT", "surface"), t=("TMP", "2 m above ground"), d=("DPT", "2 m above ground"),
                                                              w=("WIND", "10 m above ground")))
                except FileNotFoundError:
                    self.cache[t] = None
            if self.cache[t]:
                f, grid = self.cache[t]
                k = grid.nearest(lat, lon)
                pick = lambda key, off: np.where(k >= 0, f[key][np.maximum(k, 0)] - off, np.nan).astype(np.float32)
                return f"{t:%H%M}Z", pick("z", 0.0), pick("t", 273.15), pick("d", 273.15), pick("w", 0.0) if "w" in f else None
            t -= timedelta(minutes=15)
        return None, None, None, None, None


# ------------------------------------------------------------------------------------------------ GOES cloud-top temperature
def _s3_keys(base, prefix):
    r = get(f"{base}/?list-type=2&prefix={prefix}")
    return re.findall(r"<Key>([^<]+)</Key>", r.text if r else "")


def goes_scan_angles(lat, lon, lon0, req=6378137.0, rpol=6356752.31414, H=42164160.0):
    """Latitude/longitude to ABI fixed-grid scan angles (radians), and whether the point is visible."""
    lat, lon = np.radians(lat), np.radians(lon - lon0)
    e2 = 1 - (rpol / req) ** 2
    phi = np.arctan((rpol / req) ** 2 * np.tan(lat))
    rc = rpol / np.sqrt(1 - e2 * np.cos(phi) ** 2)
    sx, sy, sz = H - rc * np.cos(phi) * np.cos(lon), -rc * np.cos(phi) * np.sin(lon), rc * np.sin(phi)
    visible = H * (H - sx) >= sy ** 2 + (req / rpol) ** 2 * sz ** 2
    return np.arcsin(-sy / np.sqrt(sx ** 2 + sy ** 2 + sz ** 2)), np.arctan(sz / sx), visible


class Goes:
    def __init__(self):
        self.cache = {}

    def _scan(self, side, when):
        for back in (0, 1):
            t = when - timedelta(hours=back)
            keys = _s3_keys(GOES[side], f"ABI-L2-ACHTF/{t:%Y}/{t.timetuple().tm_yday:03d}/{t:%H}/")
            done = []
            for k in keys:
                m = re.search(r"_s(\d{13})", k)
                start = datetime.strptime(m.group(1), "%Y%j%H%M%S").replace(tzinfo=UTC)
                if start <= when:
                    done.append((start, k))
            if done:
                return max(done)
        return None

    def at(self, when, lat, lon):
        """(label, cloud-top temperature degC, NaN where clear or unavailable)."""
        import netCDF4
        out = np.full(lat.shape, np.nan, np.float32)
        labels = []
        for side, sel in (("east", lon >= -105.0), ("west", lon < -105.0)):
            found = self._scan(side, when)
            if not found:
                continue
            start, key = found
            if key not in self.cache:
                blob = get(f"{GOES[side]}/{key}").content
                with tempfile.NamedTemporaryFile(suffix=".nc", delete=False) as f:
                    f.write(blob)
                with netCDF4.Dataset(f.name) as d:
                    x, y = np.asarray(d["x"][:], float), np.asarray(d["y"][:], float)
                    temp = np.ma.filled(d["TEMP"][:].astype(np.float32), np.nan)
                    lon0 = float(d["goes_imager_projection"].longitude_of_projection_origin)
                os.unlink(f.name)
                self.cache[key] = (x, y, temp, lon0)
            x, y, temp, lon0 = self.cache[key]
            ax, ay, vis = goes_scan_angles(lat[sel], lon[sel], lon0)
            i = np.rint((ax - x[0]) / (x[1] - x[0])).astype(np.int64)
            j = np.rint((ay - y[0]) / (y[1] - y[0])).astype(np.int64)
            ok = vis & (i >= 0) & (i < x.size) & (j >= 0) & (j < y.size)
            out[sel] = np.where(ok, temp[np.where(ok, j, 0), np.where(ok, i, 0)] - 273.15, np.nan)
            labels.append(f"{side} {start:%H%M}Z")
        return (", ".join(labels) or None), out


# ------------------------------------------------------------------------------------------------ surface reports
RAIN, SNOW, SLEET, ZR = (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)


def wx_probs(wx):
    """METAR present-weather string to class shares, or None.  UP (unknown precipitation) and vicinity reports are ignored."""
    found = set()
    for tok in (wx or "").split():
        if tok.startswith("VC") or tok.startswith("RE"):
            continue
        body = tok.lstrip("+-")
        if body.startswith("FZ") and ("RA" in body or "DZ" in body):
            found.add(ZR)
            body = body.replace("FZ", "").replace("RA", "").replace("DZ", "")
        if "PL" in body:
            found.add(SLEET)
        if "SN" in body or "SG" in body:
            if not body.startswith(("BL", "DR")):
                found.add(SNOW)
        if "RA" in body or "DZ" in body:
            found.add(RAIN)
    if not found:
        return None
    return tuple(np.mean(sorted(found), axis=0).tolist())


def parse_metar_csv(text, when, window_min=C.OB_WINDOW_MIN):
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.startswith("raw_text")), None)
    if start is None:
        raise ValueError("METAR CSV header not found")
    best = {}
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        try:
            t = datetime.fromisoformat(row["observation_time"].replace("Z", "+00:00"))
            lat, lon = float(row["latitude"]), float(row["longitude"])
        except (ValueError, KeyError, TypeError):
            continue
        age = (when - t).total_seconds() / 60
        sid = row.get("station_id")
        if not (-5 <= age <= window_min) or (sid in best and best[sid][0] <= age):
            continue
        try:
            z = float(row.get("elevation_m") or "nan")
        except ValueError:
            z = float("nan")
        best[sid] = (age, lat, lon, z, wx_probs(row.get("wx_string")))
    return [dict(age=a, lat=la, lon=lo, z=z, p=p, kind="metar") for a, la, lo, z, p in best.values() if p]


def metars(when):
    """The cache file holds only the latest report of each station, so it serves the newest frames; older frames get fewer METARs."""
    r = get(METAR_URL)
    data = r.content
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data.decode("utf-8", "replace")


def mping_probs(desc):
    d = (desc or "").lower()
    if "test" in d or d.startswith("none") or "hail" in d:
        return None
    found = set()
    if "freezing" in d and ("rain" in d or "drizzle" in d):
        found.add(ZR)
        d = d.replace("freezing rain", "").replace("freezing drizzle", "")
    if "ice pellet" in d or "sleet" in d:
        found.add(SLEET)
    if "snow" in d:
        found.add(SNOW)
    if "rain" in d or "drizzle" in d:
        found.add(RAIN)
    return tuple(np.mean(sorted(found), axis=0).tolist()) if found else None


def mping(when, token, window_min=C.OB_WINDOW_MIN):
    url, params, out = MPING_URL, dict(category="Rain/Snow", obtime_gte=f"{when - timedelta(minutes=window_min):%Y-%m-%d %H:%M:%S}",
                                       obtime_lte=f"{when + timedelta(minutes=5):%Y-%m-%d %H:%M:%S}"), []
    for _ in range(20):
        j = get(url, params=params, headers={"Authorization": f"Token {token}", "Accept": "application/json"}).json()
        for rep in j.get("results", []):
            p = mping_probs(rep.get("description"))
            if not p:
                continue
            lon, lat = rep["geom"]["coordinates"][:2]
            t = datetime.fromisoformat(rep["obtime"].replace("Z", "+00:00"))
            out.append(dict(age=(when - t).total_seconds() / 60, lat=lat, lon=lon, z=float("nan"), p=p, kind="mping"))
        url, params = j.get("next"), None
        if not url:
            break
        url = url.replace("http://", "https://")
    return out
