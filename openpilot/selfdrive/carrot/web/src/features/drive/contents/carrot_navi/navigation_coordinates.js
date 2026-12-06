export function wgs84ToGcj02(lon, lat) {
  if (lon < 72.004 || lon > 137.8347 || lat < .8293 || lat > 55.8271) return [lon, lat];
  const {PI, sin, cos, sqrt, abs} = Math;
  const x = lon - 105, y = lat - 35;
  const common = (20 * sin(6 * x * PI) + 20 * sin(2 * x * PI)) * 2 / 3;
  const dLat = -100 + 2*x + 3*y + .2*y*y + .1*x*y + .2*sqrt(abs(x)) + common
    + (20*sin(y*PI) + 40*sin(y*PI/3) + 160*sin(y*PI/12) + 320*sin(y*PI/30)) * 2/3;
  const dLon = 300 + x + 2*y + .1*x*x + .1*x*y + .1*sqrt(abs(x)) + common
    + (20*sin(x*PI) + 40*sin(x*PI/3) + 150*sin(x*PI/12) + 300*sin(x*PI/30)) * 2/3;
  const radians = lat * PI / 180;
  const eccentricity = .00669342162296594323;
  const magic = 1 - eccentricity * sin(radians) ** 2;
  const radius = 6378245;
  return [
    lon + dLon * 180 / (radius / sqrt(magic) * cos(radians) * PI),
    lat + dLat * 180 / (radius * (1 - eccentricity) / (magic * sqrt(magic)) * PI),
  ];
}

export function projectOemPoint(point, origin) {
  const [lon, lat] = wgs84ToGcj02(...point);
  return [(lon - origin[0]) * 111320 * Math.cos(origin[1] * Math.PI / 180), (lat - origin[1]) * 111320];
}

export function unprojectOemPoint([x, y], [lon, lat]) {
  return [lon + x / (111320 * Math.cos(lat * Math.PI / 180)), lat + y / 111320];
}
