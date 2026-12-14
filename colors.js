/* Reflectivity + precipitation type ramps, copied unchanged from the RRFS+HRRR Winter Weather Blender (app.js). */
'use strict';
// ---- reflectivity colors, sampled from the WeatherBELL HRRR "Composite Reflectivity + Precip Type" colorbars (the 2 Mar 2025 image you supplied)
// Rain: 63 cells of 1 dBZ, 9 to 72 dBZ (nothing is drawn under 9). Snow, sleet and freezing rain: 30 cells each across the same range.
// The picture does not label the frozen-type bars, so spreading them over 9-72 dBZ is an assumption; the colors themselves are read off the image.
const REFL_MIN = 9, REFL_MAX = 72, REFL_N = REFL_MAX - REFL_MIN;
const REFL_RAIN = [
  '#c9c9c9', '#c5c5c6', '#b1b1b1', '#a3a3a4', '#959595', '#767676', '#686869', '#5a5a5a', '#4c784c',
  '#448944', '#3c993c', '#28bf28', '#1cd31c', '#0ee70e', '#02fd02', '#0af50a', '#11ec11', '#24db24',
  '#2cd32c', '#30c930', '#2ab32a', '#28a728', '#269d26', '#2e911e', '#52a318', '#74b314', '#bbd506',
  '#dde502', '#efed0a', '#efe736', '#efe54c', '#efe162', '#efd378', '#eec168', '#efb158', '#ee8d37',
  '#ee7c26', '#ee6e22', '#f75626', '#fb442b', '#fb442b', '#f13435', '#f13435', '#d33048', '#b42f5a',
  '#b13060', '#b13060', '#b13060', '#b13060', '#b13060', '#b13060', '#b43a84', '#b43a84', '#b64cbe',
  '#c14dd7', '#c14dd7', '#dd24e8', '#ee16f5', '#ee16f5', '#fe3ffe', '#fe3ffe', '#fd7dfd', '#ffd5ff',
];
const REFL_FROZEN30 = {
  snow: [
  '#c9ffff', '#bbf5ff', '#adebff', '#a1e1ff', '#93d7ff', '#85cdff', '#78c1ff', '#6ab7ff', '#5cadff', '#50a3ff',
  '#4299ff', '#348fff', '#2885ff', '#1a7aff', '#1a7aff', '#005ef5', '#005ef5', '#0058eb', '#0050e1', '#024bd5',
  '#0042cb', '#003cc0', '#0036b7', '#002eab', '#0028a1', '#002297', '#001a8d', '#001481', '#000d76', '#00076c',
],
  sleet: [
  '#f9ddcc', '#f9ddcc', '#f9ddcc', '#f9d0c1', '#f9d0c1', '#f9d0c1', '#f9c5b7', '#f9c5b7', '#f9bbae', '#f9bbae',
  '#f8b5a4', '#f9aca0', '#f9aca0', '#f99f94', '#f99f94', '#f99f94', '#f9958b', '#f9958b', '#f88d85', '#f88d85',
  '#f98078', '#f98078', '#f98078', '#f8766f', '#f7706e', '#f7706e', '#f96963', '#f96963', '#f95957', '#f95957',
],
  zr: [
  '#fc92ef', '#fc92ef', '#f386e9', '#f386e9', '#eb78df', '#eb78df', '#eb78df', '#eb78df', '#e36cd7', '#e36cd7',
  '#dc5fcf', '#dc5fcf', '#d14dc3', '#d14dc3', '#d14dc3', '#d14dc3', '#c740ba', '#c740ba', '#c740ba', '#bd2faf',
  '#bd2faf', '#bd2faf', '#b524a7', '#b31ea3', '#af189f', '#af189f', '#a9119b', '#a9119b', '#8f0c91', '#5e0881',
],
};
const reflSpread = (a) => Array.from({ length: REFL_N }, (_, i) => a[Math.min(a.length - 1, Math.floor(i * a.length / REFL_N))]);
const REFL_BY_TYPE = { rain: REFL_RAIN, snow: reflSpread(REFL_FROZEN30.snow), sleet: reflSpread(REFL_FROZEN30.sleet), zr: reflSpread(REFL_FROZEN30.zr) };
