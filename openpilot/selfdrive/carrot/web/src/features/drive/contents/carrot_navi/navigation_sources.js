import {createBenchNavigation} from "./bench_navigation.js";
import {createNavigationMap} from "./navigation_map.js";
import {projectOemPoint, wgs84ToGcj02} from "./navigation_coordinates.js";

const SOURCE_KEY = "carrot.navigation.source";
const SOURCES = ["auto", "byd", "phone"];
const MAX_FRAME_AGE_MS = 10_000;
const EMPTY_GEOMETRY = {};
const BYD_STATUS_MESSAGES = {
  checking: ["web_navi_byd_checking", "正在检查原车高精地图"],
  missing: ["web_navi_byd_missing", "原车高精地图未接入"],
  error: ["web_navi_byd_error", "读取原车高精地图失败"],
  received: ["web_navi_byd_wait", "暂无有效的原车地图数据"],
};

function coordinates(point) {
  const [lon, lat] = Array.isArray(point) ? point : [point?.longitude, point?.latitude];
  return Number.isFinite(lon) && Math.abs(lon) <= 180
    && Number.isFinite(lat) && Math.abs(lat) <= 90 ? [lon, lat] : null;
}

function line(points) {
  if (!Array.isArray(points)) return [];
  return points.slice(0, 4096).map(coordinates).filter(Boolean);
}

export function bydGeometry(data, now = Date.now()) {
  if (data?.type !== "FeatureCollection" || !Number.isFinite(data.updatedAtMs)
      || now - data.updatedAtMs > MAX_FRAME_AGE_MS || data.updatedAtMs > now + 3000
      || !Array.isArray(data.features)) return null;
  const result = {lanes: [], routes: [], position: null};
  for (const feature of data.features.slice(0, 128)) {
    const geometry = feature?.geometry;
    const kind = feature?.properties?.kind;
    if (kind === "vehicle" && geometry?.type === "Point") {
      result.position = coordinates(geometry.coordinates);
    }
    if (geometry?.type !== "LineString" || !["lane", "route"].includes(kind)) continue;
    const points = line(geometry.coordinates);
    if (points.length >= 2) result[kind === "lane" ? "lanes" : "routes"].push(points);
  }
  return result.lanes.length || result.routes.length ? result : null;
}

export function bydRoadCache(data) {
  if (data?.coordinateSpace !== "local-metres" || !Array.isArray(data.roads)) return null;
  const roads = data.roads.slice(0, 128).filter((path) =>
    Array.isArray(path) && path.length >= 2 && path.length <= 4096
    && path.every((point) => Array.isArray(point) && point.length === 2
      && point.every((value) => Number.isFinite(value) && Math.abs(value) <= 10_000)));
  return roads.length ? {roads, lanes: [], routes: [], position: null,
    ...(Number.isFinite(data.fetchedAtMs) ? {fetchedAtMs: data.fetchedAtMs} : {})} : null;
}

export function bydLaneCache(data) {
  if (data?.coordinateSpace !== "gcj02" || !Number.isFinite(data.fetchedAtMs)
      || !Array.isArray(data.lanes)) return null;
  const lanes = data.lanes.slice(0, 128).map(line).filter((path) => path.length >= 2);
  return lanes.length ? {lanes, fetchedAtMs: data.fetchedAtMs} : null;
}

function nearbyLanes(cache, fix) {
  if (!cache || !fix) return null;
  const [lon, lat] = wgs84ToGcj02(...fix.position);
  const eastScale = 111320 * Math.cos(lat * Math.PI / 180);
  return cache.lanes.some((path) => path.some(([x, y]) =>
    Math.hypot((x - lon) * eastScale, (y - lat) * 111320) <= 1000)) ? cache : null;
}

export function freshBenchFix(data, now = Date.now()) {
  const position = coordinates(data?.position);
  if (!position || !Number.isFinite(data.stampMs) || data.stampMs > now + 1000
      || now - data.stampMs > 5000) return null;
  return {position, stampMs: data.stampMs};
}

export function phoneGeometry(state) {
  if (!state?.connected || !state.route?.meta?.present
      || !state.navigationStatus?.routePresent) return null;
  const route = line(state.route.polyline);
  if (route.length < 2) return null;
  return {lanes: [], routes: [route],
    position: state.vehicle?.meta?.present ? coordinates(state.vehicle) : null};
}

export function visibleSource(mode, video, byd, phone, phoneActive = false, roadCache = null) {
  if (mode !== "byd" && video) return "phone-video";
  if (mode !== "phone" && byd) return "byd-map";
  if (mode !== "byd" && phone) return "phone-route";
  if (mode !== "phone" && roadCache) return "byd-road-map";
  if (mode === "byd") return "byd-wait";
  return mode === "auto" && !phoneActive ? "auto-wait" : "phone-wait";
}

export function createNavigationSources(pane, target) {
  const select = pane.querySelector?.("[data-navi-source]");
  const surface = pane.querySelector?.("[data-navi-geometry]");
  if (!select || !surface) return null;
  const map = createNavigationMap(surface, target);
  const label = surface.querySelector("[data-navi-geometry-label]");
  const searchPanel = pane.querySelector("[data-bench-nav]");
  const endButton = pane.querySelector("[data-bench-nav-end]");
  const endError = pane.querySelector("[data-bench-nav-end-error]");
  let mode = "auto", data = null, lastRead = -Infinity, busy = false;
  let roadCache = null, laneCache = null;
  let state = null, geometry = null, geometryKey = [];
  let bydStatus = "checking";
  let showsSurface = false;
  let input = {};
  let live = null, route = null, destination = null, following = false;
  let lastReadFix = -Infinity, readingFix = false;
  let fitView = false;
  const bench = createBenchNavigation(searchPanel?.tagName === "DETAILS" && endButton && endError ? searchPanel : null,
    endButton, endError, target,
    () => freshBenchFix(live), (points, active = false, place) => {
      if (!active || !route) fitView = true;
      const nextRoute = points ? line(points) : null;
      if (nextRoute?.length !== route?.length || !nextRoute?.every(([lon, lat], index) =>
        route[index][0] === lon && route[index][1] === lat)) route = nextRoute;
      destination = coordinates(place);
      following = active;
      render();
    });
  try {
    const saved = target.localStorage.getItem(SOURCE_KEY);
    if (SOURCES.includes(saved)) mode = saved;
  } catch (_) {}
  select.value = mode;

  function render() {
    const byd = bydGeometry(data);
    const phone = input.phoneFresh ? phoneGeometry(state) : null;
    const base = visibleSource(mode, input.video, byd, phone, input.phoneActive, roadCache);
    const localRoute = route?.length >= 2 && ["byd-map", "byd-road-map", "byd-wait", "auto-wait"].includes(base);
    const source = localRoute ? "bench-route" : base;
    pane.dataset.naviSource = source;
    const fix = freshBenchFix(live);
    const origin = roadCache?.fetchedAtMs && roadCache.fetchedAtMs === live?.roadFetchedAtMs
      ? coordinates(live.roadOrigin) : null;
    const cachedLanes = (source === "bench-route" || source === "byd-road-map")
      ? nearbyLanes(laneCache, fix) : null;
    const anchor = origin?.join(",");
    const frame = source === "byd-map" || (localRoute && byd) ? data : source === "phone-route" ? state : null;
    const cache = source === "byd-road-map" || (source === "bench-route" && origin) ? roadCache : null;
    const key = [source, frame, cache, cachedLanes, anchor, localRoute ? route : null, localRoute ? destination?.join(",") : null];
    if (key.some((value, index) => value !== geometryKey[index])) {
      geometryKey = key;
      geometry = source === "byd-map" ? byd : source === "phone-route" ? phone
        : source === "byd-road-map" ? {...roadCache, oemLanes: cachedLanes?.lanes, origin}
        : source === "bench-route" ? {roads: cache?.roads, lanes: byd?.lanes, oemLanes: cachedLanes?.lanes, routes: [route], origin, destination} : null;
    }
    let position = geometry?.position;
    if (source === "bench-route" || source === "byd-map" || source === "auto-wait" || source === "byd-wait") {
      position = fix?.position || position;
    } else if (source === "byd-road-map" && origin && fix
        && Math.hypot(...projectOemPoint(fix.position, origin)) < 3000) {
      position = fix.position;
    }
    showsSurface = Boolean(input.visible && (geometry || source === "byd-wait" || source === "auto-wait"));
    surface.hidden = !showsSurface;
    bench?.setVisible(Boolean(input.visible && mode !== "phone" && base !== "phone-video"));
    if (!showsSurface) return;
    map?.show(geometry || (position ? EMPTY_GEOMETRY : null), position,
      {fitView, navigating: Boolean(localRoute && following)});
    if (geometry || position) fitView = false;
    const translate = (key, fallback) => target.getUIText?.(key, fallback) || fallback;
    let message;
    if (source === "byd-map") {
      message = byd.lanes.length ? translate("web_navi_byd", "原车高精地图")
        : translate("web_navi_byd_route", "原车路线");
    } else if (source === "byd-road-map") {
      message = translate("web_navi_byd_road_cache", "原车道路中心线（缓存）");
      if (cachedLanes) message = "原车车道地图（缓存）";
      if (position) message += " · 实时车辆位置";
    } else if (source === "bench-route") {
      const marker = position ? " · 实时车辆位置" : "";
      const laneStatus = following ? (byd?.lanes.length ? " · 原车车道数据"
        : cachedLanes ? " · 原车车道数据（缓存）" : " · 暂无车道数据") : "";
      message = (following ? "导航路线" : "驾车路线预览") + marker + laneStatus;
    } else if (source === "phone-route") {
      message = translate("web_navi_phone_route", "Carrot Navi 路线");
    } else {
      const bydMessage = translate(...BYD_STATUS_MESSAGES[bydStatus]);
      message = source === "auto-wait"
        ? bydMessage + "\n" + translate("web_navi_phone_disconnected", "Carrot Navi 手机未连接")
        : bydMessage;
    }
    if (label.textContent !== message) label.textContent = message;
  }

  async function readFix() {
    readingFix = true;
    lastReadFix = target.performance.now();
    try {
      const response = await target.fetch("/bench-nav-live/state.json", {
        cache: "no-store", signal: target.AbortSignal.timeout(2000),
      });
      if (response.ok) live = await response.json();
      render();
      await bench?.refresh();
    } catch (_) {
    } finally {
      readingFix = false;
      render();
    }
  }

  async function readByd() {
    busy = true;
    lastRead = target.performance.now();
    try {
      // The device-side map adapter supplies fresh WGS84 GeoJSON here.
      const response = await target.fetch("/assets/byd-navigation.json", {
        cache: "no-store", signal: target.AbortSignal.timeout(3000),
      });
      data = response.ok ? await response.json() : null;
      bydStatus = response.ok ? "received" : response.status === 404 ? "missing" : "error";
    } catch (_) {
      data = null;
      bydStatus = "error";
    }
    async function readCache(path, parse, current) {
      try {
        const response = await target.fetch(path, {
          cache: "no-store", signal: target.AbortSignal.timeout(3000),
        });
        if (response.ok) {
          const value = parse(await response.json());
          if (!value || !current || value.fetchedAtMs !== current.fetchedAtMs) return value;
        } else if (response.status === 404) {
          return null;
        }
      } catch (_) {}
      return current;
    }

    [roadCache, laneCache] = await Promise.all([
      readCache("/byd-road-cache.json", bydRoadCache, roadCache),
      readCache("/assets/byd-lane-cache.json", bydLaneCache, laneCache),
    ]);
    busy = false;
    render();
  }

  select.addEventListener("change", () => {
    mode = select.value;
    try { target.localStorage.setItem(SOURCE_KEY, mode); } catch (_) {}
    update(input);
  });

  function update(next) {
    input = next;
    render();
    if (input.visible && mode !== "phone" && !(mode === "auto" && input.video)
        && !busy && target.performance.now() - lastRead >= 3000) void readByd();
    if (bench && input.visible && mode !== "phone" && !readingFix
        && target.performance.now() - lastReadFix >= 1500) void readFix();
  }

  return {
    update,
    setPhoneState(next) { state = next; },
    get phoneAllowed() { return mode !== "byd"; },
    get showsSurface() { return showsSurface; },
    onChange(callback) { select.addEventListener("change", callback); },
  };
}
