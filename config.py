"""Everything tunable: domain, blend weights, thresholds.  The weights are expert first guesses, NOT fitted to verification data."""

# output grid: 0.02 deg (every 2 x 2 block of 0.01 deg MRMS cells, keeping the strongest echo), row 0 = north
NY, NX, DD = 1750, 3500, 0.02
LAT0, LON0 = 54.99, -129.99          # centre of cell (0, 0)

MIN_DBZ = 9                          # nothing is classified or drawn below this (same floor as the blender's radar ramp)
MAX_FRAMES = 12                      # length of the loop
FRAME_MINUTES = 10                   # spacing of the loop's frames
BACKFILL = 6                         # most frames one build may add

CLASSES = ("rain", "snow", "sleet", "zr")

# background blend (renormalised when a member is missing)
W_MODEL = dict(hrrr_bourgouin=0.45, rrfs_bourgouin=0.30, hrrr_micro=0.25)

LEVELS = list(range(1000, 499, -25))  # hPa

# RTMA correction of the model's low levels: full at the ground, fading to zero this far above it
RTMA_DEPTH_HPA = 75.0

# decision tree
TW_RAIN = 3.0            # surface wet-bulb at or above this: rain
TW_NO_ZR = 0.5           # above this there is no freezing rain
TW_ALL_ZR = -0.7         # below this liquid reaching the ground freezes
COLD_COLUMN_METW = 2.0   # J/kg of melting energy under which the column counts as never melting
WARM_TOP_C = -8.0        # cloud tops warmer than this: ice unlikely (drizzle / freezing drizzle)
WARM_TOP_DBZ = 25        # ... only applied to echoes weaker than this

# radar melting layer
BB_MIN_AGL = 300.0       # bright-band bottom at least this high above ground counts as melting aloft
BB_SHIFT = 0.7           # largest share of the snow probability the radar may move
BB_UNCONFIRMED = 0.4     # strength of a bright band that correlation coefficient does not confirm
CC_HEIGHTS_M = (500, 1000, 1500, 2000, 2500, 3000)   # MergedRhoHV levels read (MSL)
CC_LO, CC_HI, CC_MIN_DBZ = 0.80, 0.97, 20

# hourly precipitation rate
SLEET_RATIO = 3.0                    # sleet depth per unit of liquid (a rule of thumb)
SNOW_DBZ_CAP = 40.0                  # reflectivity ceiling when snow liquid is recomputed, against melting-snow spikes
DEFAULT_WIND_KT = 5.0                # FRAM wind where RTMA has none
RATE_MIN, RATE_MAX = 0.001, 20.0     # in/h range of the one-byte log code (app.js holds the same two numbers)

# detailed winter types (detail.py)
DRIZZLE_DBZ = 20                     # echoes at or above this are not called drizzle
WET_SNOW_TW = -0.5                   # snow with a surface wet-bulb this warm or warmer is wet snow
PELLET_LAPSE = 8.0                   # degC/km over the lowest 2 km: convective enough for snow pellets
PELLET_DBZ = 20
MIX_PROB = 0.30                      # both types at least this likely: reported as a mix

# environment grid: current-hour model fields everywhere, echo or not
ENV_NY, ENV_NX, ENV_DD = 700, 1400, 0.05
ENV_LAT0, ENV_LON0 = 54.975, -129.975          # centre of cell (0, 0)

# surface reports
OB_RADIUS_KM = 80.0      # search radius
OB_SCALE_KM = 35.0       # Gaussian distance scale
OB_TAU_MIN = 30.0        # e-folding age
OB_ZSCALE_M = 200.0      # elevation-difference scale
OB_WINDOW_MIN = 60       # reports older than this are ignored
OB_MAX_ALPHA = 0.9       # reports never take over completely
OB_TRUST = dict(metar=0.9, mping=0.7)
