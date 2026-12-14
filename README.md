# Live Radar + Precipitation Type

A GitHub Pages map of CONUS radar coloured by precipitation type. A GitHub Action runs about every 10 minutes, classifies each MRMS base-reflectivity echo of 9 dBZ or more on a 0.02° grid, and keeps a loop of the last 12 frames.

**Experimental.** The weights and thresholds are first guesses and have not been verified against observations. Not for safety decisions.

## Set up (once)

1. Push these files to `main`.
2. Settings > Pages > Source: **GitHub Actions**.
3. Actions > "Update radar" > Run workflow. The site is `https://aaronperry-dev.github.io/live-radar-precip-type/`.
4. Optional: request an mPING API key and save it as the repository secret `MPING_TOKEN` (Settings > Secrets and variables > Actions). Without it the build runs with no mPING reports.

GitHub often starts scheduled runs late, and pauses schedules after 60 days without repository activity.

## Inputs

| Input | Source | Role |
| --- | --- | --- |
| Base reflectivity | MRMS `MergedBaseReflectivityQC` | where precipitation is, and its intensity |
| HRRR pressure levels | NOAA AWS, two hours bracketing the radar time | Bourgouin profile (45%) and model p-type (25%) |
| RRFS pressure levels | NOAA AWS, newest 00/06/12/18Z run | Bourgouin profile (30%) |
| RTMA rapid update | 2 m temperature, dew point, terrain height | replaces the model surface; correction fades out 75 hPa up |
| Bright band, radar quality | MRMS | melting aloft |
| Correlation coefficient | MRMS `MergedRhoHV`, 0.5 to 3 km | confirms the melting layer |
| Cloud-top temperature | GOES-19 and GOES-18 `ABI-L2-ACHTF` | warm-top drizzle rule |
| METAR, mPING | aviationweather.gov, mping.ou.edu | pull nearby cells toward reports |

No separate DEM is used. Terrain comes with RTMA and the models.

## Method (`classify.py`, numbers in `config.py`)

1. **Blend** the three background members. A missing member is dropped and the weights renormalised.
2. **Radar melting layer:** a bright-band bottom 300 m or more above ground, or a correlation-coefficient dip (0.80 to 0.97 at 20 dBZ or more), moves up to 70% of the snow probability to rain (surface wet-bulb above 0 °C) or to freezing rain and sleet. Scaled by radar quality; weaker if the two do not agree. It never adds snow.
3. **Warm cloud tops** (above -8 °C) over echoes under 25 dBZ: snow and sleet become drizzle or freezing drizzle.
4. **Decision tree** on surface wet-bulb: 3 °C or more is rain; no freezing rain above 0.5 °C; rain below -0.7 °C is freezing rain; a column that never melts is snow.
5. **Surface reports** within 80 km, weighted by distance, age, elevation difference and type of report.

The hover box shows just the type and the value of the product on screen, for example `Snow - 24 dBZ`.

## Precipitation rate (`rate.py`)

The intensity at the frame time as inches per hour. It is not an accumulation. Liquid comes from the MRMS surface precipitation rate, then by type:

| Type | Shown | Conversion |
|---|---|---|
| Rain | liquid | none |
| Snow | snow depth | Kuchera ratio from the warmest temperature up to 500 hPa. Where MRMS rated the cell as rain, liquid is recomputed with Z = 75 S^2 (40 dBZ cap) |
| Sleet | pellet depth | 3 x liquid (rule of thumb) |
| Freezing rain | ice on an elevated flat surface | FRAM (Sanders and Barjenbruch 2016) from liquid rate, wet-bulb and RTMA wind. Radial ice on wires is about 0.4 x this |

FRAM inputs are limited here: rate at least 0.02 in/h, wet-bulb no colder than -10 C, ratio no higher than 1/0.917.

## Precipitation Type and winter grids (`detail.py`)

The **Precipitation Type** view refines the four classes on radar echoes: rain, drizzle, freezing drizzle, freezing rain, sleet, snow, wet snow, snow pellets and three mixes. These are rules of thumb that have not been verified.

The **Winter grids** are the current hour everywhere, echo or not, from HRRR and RRFS with RTMA at the surface, on a 0.05 degree grid: type if precipitation falls, surface wet-bulb, warmest wet-bulb aloft, Kuchera snow ratio, saturated -12 to -18 C depth and snow level. They are not a forecast. Both wet-bulb grids carry a red 32 F (0 C) line and a blue 28 F (-2.2 C) line, contoured from smoothed fields (more smoothing when zoomed out). Color ramps are ColorBrewer.

### Contour lines over the radar

Under **Layers**, any of these can be drawn as lines (no fill) on top of the radar, precipitation type, rate, confidence or any winter grid: surface wet-bulb (32 F red, 28 F blue), warmest wet-bulb aloft (the same, dashed), snow ratio (10, 15, 20 to 1), snow level (1,000, 2,000, 4,000 ft) and snow growth zone depth (2,000, 4,000 ft). Lines are for the current model hour only, so they stay put while the radar loops; the legend shows their time.

Where a model column has no saturated air at all but radar shows precipitation, ice aloft is now assumed. The unmodified scheme would call that freezing rain or rain.

## Map tools

- **Search:** city, ZIP or `lat, lon`. Names and ZIPs are looked up with OpenStreetMap Nominatim when you press Go (no autocomplete, per its usage policy).
- **Region menu:** fixed views from Northern New England to CONUS.
- **NWS alerts:** winter products are drawn under the radar in official NWS colors; cold, freeze and frost products are off until turned on in Layers. Click an area for its name and time. The browser reads the NWS map service directly every 2 minutes.

## Limits

- Correlation coefficient comes from the MRMS mosaic, not Level II; the CC melting test is a simple heuristic.
- The METAR cache holds only each station's latest report, so older frames get fewer METARs.
- Within about 1 °C of freezing the answer is sensitive to the method. On a 14 December 2026 test frame it showed snow over 17.7% of echoes against 9.3% for MRMS `PrecipFlag`, with 91% of cells agreeing on snow or not snow.
- Spectral bin classification and machine learning are not implemented.

## Local run

```bash
pip install -r requirements.txt
python -m pytest -q
python build.py --out site/data
cp index.html style.css app.js colors.js basemap.js basemap.json leaflet.js leaflet.css site/
python -m http.server -d site
```

`make_basemap.py` rebuilds `basemap.json` (Natural Earth, GeoNames). The colour ramps, thermodynamics and basemap renderer come from the RRFS+HRRR Winter Weather Blender.
