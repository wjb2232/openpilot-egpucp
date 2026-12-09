import {unprojectOemPoint, wgs84ToGcj02} from "./navigation_coordinates.js";
import {cachedTileLayer, createOfflineRoadTiles, OFFLINE_ROAD_ATTRIBUTION} from "./offline_road_tiles.js";

const ROAD_TILES = "https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}";
const SATELLITE_TILES = "https://webst01.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}";
const ROADNET_TILES = "https://webst01.is.autonavi.com/appmaptile?style=8&x={x}&y={y}&z={z}";
const BASEMAPS = {road: [ROAD_TILES], satellite: [SATELLITE_TILES], hybrid: [SATELLITE_TILES, ROADNET_TILES]};
const BASEMAP_KEY = "carrot.navigation.basemap";
const FOLLOW_ZOOM = 20;

const latLng = ([lon, lat]) => [lat, lon];
const geographicPoint = ([lon, lat]) => latLng(wgs84ToGcj02(lon, lat));

function routeUpAngle(delta) {
  return delta.x || delta.y ? Math.atan2(-delta.x, -delta.y) : 0;
}

function rotatePoint(L, point, angle) {
  const cos = Math.cos(angle), sin = Math.sin(angle);
  return L.point(point.x * cos - point.y * sin, point.x * sin + point.y * cos);
}

export function createNavigationMap(surface, target) {
  const element = surface.querySelector("[data-navi-map]");
  const controls = surface.querySelector("[data-navi-zoom]");
  const direction = surface.querySelector("[data-map-destination-direction]");
  const layerSelect = surface.querySelector("[data-map-layer]");
  const tileStatus = surface.querySelector("[data-map-tile-status]");
  const L = target.L;
  let map, lines, vehicle, local, selection = "road";
  let tiles = [];
  let lastGeometry, lastPosition, routePoints, destination;
  let navigating = false, view = "fit", applyingView = false;
  if (!element) return null;
  if (!L) return {show() { element.hidden = true; }};
  const roadCache = createOfflineRoadTiles(target);
  const fitButton = controls.querySelector('[data-map-zoom="fit"]');
  const overviewButton = controls.querySelector('[data-map-zoom="overview"]');
  const locateButton = controls.querySelector('[data-map-zoom="locate"]');
  try {
    const saved = target.localStorage.getItem(BASEMAP_KEY);
    if (Object.hasOwn(BASEMAPS, saved)) selection = saved;
  } catch (_) {}
  layerSelect.value = selection;

  function setBasemap() {
    if (!map || local) return;
    for (const {layer} of tiles) layer.remove();
    tileStatus.hidden = true;
    const layers = BASEMAPS[selection].map((url, index) => {
      const onlineAttribution = '© <a href="https://www.amap.com/" target="_blank" rel="noopener">高德地图</a>';
      const options = {
        attribution: index === 0 ? onlineAttribution : undefined,
        maxNativeZoom: 18,
        maxZoom: 21,
        zIndex: index + 1,
      };
      const mode = index ? "overlay" : selection === "satellite" ? "imagery" : selection;
      const layer = mode === "hybrid" ? L.tileLayer(url, options)
        : cachedTileLayer(L, target, roadCache, url, {...options, attribution: OFFLINE_ROAD_ATTRIBUTION
          + (index === 0 ? " · " + onlineAttribution : "")}, mode);
      return {layer, mode, offline: false, unavailable: false};
    });
    tiles = layers;
    for (const entry of layers) {
      function updateTileStatus() {
        if (tiles !== layers) return;
        const container = entry.layer.getContainer();
        const entries = Array.from(container?.querySelectorAll("[data-map-source]") ?? []);
        const images = Array.from(container?.querySelectorAll("img") ?? []);
        entry.offline = entries.some((tile) => tile.dataset.mapSource === "offline");
        entry.unavailable = entry.mode === "hybrid"
          ? images.length > 0 && images.every((image) => !image.naturalWidth)
          : entries.some((tile) => tile.dataset.mapSource === "missing");
        const [base, roadnet] = layers;
        tileStatus.hidden = !base.offline && !roadnet?.offline && !base.unavailable && !roadnet?.unavailable;
        tileStatus.textContent = base.unavailable
          ? (base.offline || roadnet?.offline ? "离线路网 · 部分在线底图不可用" : "在线底图暂不可用")
          : roadnet?.unavailable ? "部分路网暂不可用" : "正在使用离线路网";
      }
      entry.layer.on("load", updateTileStatus);
      entry.layer.addTo(map);
    }
  }

  function open(useLocal) {
    map?.remove();
    tiles = [];
    local = useLocal;
    lastGeometry = lastPosition = null;
    map = L.map(element, {
      ...(local ? {crs: L.CRS.Simple} : {}),
      minZoom: local ? -6 : 3,
      maxZoom: local ? 6 : 21,
      zoomControl: false,
      attributionControl: !local,
      rotate: !local,
      dragRotate: false,
      touchRotate: !local,
      trackResize: false,
      dragging: true,
      scrollWheelZoom: true,
      touchZoom: true,
    });
    const styles = [
      {color: "#40627c", weight: 5, opacity: .9},
      {color: "#a6e9fd", weight: 2},
      {color: "#1677ed", weight: 6, opacity: 1},
    ];
    lines = styles.map((style) => L.polyline([], {...style, interactive: false}).addTo(map));
    vehicle = L.circleMarker([0, 0], {
      radius: 6, color: "#553504", weight: 2, fillColor: "#ffc96e", fillOpacity: 1, interactive: false,
      className: "carrot-map-vehicle",
    });
    destination = L.circleMarker([0, 0], {
      radius: 7, color: "#ffffff", weight: 2, fillColor: "#cf364f", fillOpacity: 1, interactive: false,
      className: "carrot-map-destination",
    });
    map.on("dragstart zoomstart rotatestart", () => {
      if (!applyingView) setViewMode("manual");
    });
    layerSelect.hidden = local;
    tileStatus.hidden = true;
    if (!local) setBasemap();
  }

  function fit() {
    map.setBearing?.(0);
    const bounds = L.latLngBounds([]);
    for (const layer of lines) {
      const extent = layer.getBounds();
      if (extent.isValid()) bounds.extend(extent);
    }
    if (map.hasLayer(vehicle)) bounds.extend(vehicle.getLatLng());
    if (map.hasLayer(destination)) bounds.extend(destination.getLatLng());
    if (bounds.isValid()) map.fitBounds(bounds, {
      paddingTopLeft: [24, 52], paddingBottomRight: [24, 75],
      maxZoom: local ? 3 : 18, animate: false,
    });
  }

  function setViewMode(next) {
    view = next;
    overviewButton.setAttribute("aria-pressed", String(view === "overview"));
    direction.hidden = true;
  }

  function follow() {
    if (!map.hasLayer(vehicle)) {
      direction.hidden = true;
      return;
    }
    const position = vehicle.getLatLng();
    const end = destination.getLatLng();
    const pixel = map.project(position, FOLLOW_ZOOM);
    const angle = routeUpAngle(map.project(end, FOLLOW_ZOOM).subtract(pixel));
    const size = map.getSize();
    const offset = L.point(0, Math.min(size.y * .24, size.y / 2 - Math.min(100, size.y * .32)));
    map.setBearing?.(angle * 180 / Math.PI);
    if (map.getZoom() === FOLLOW_ZOOM) {
      const pan = map.latLngToContainerPoint(position).subtract(size.divideBy(2)).subtract(offset).round();
      if (pan.x || pan.y) map.panBy(pan, {animate: false});
    } else {
      const rotatedOffset = rotatePoint(L, offset, -(map.getBearing?.() || 0) * Math.PI / 180);
      map.setView(map.unproject(pixel.subtract(rotatedOffset), FOLLOW_ZOOM), FOLLOW_ZOOM, {animate: false});
    }
    const endOnScreen = map.latLngToContainerPoint(end);
    direction.hidden = endOnScreen.y >= 44;
  }

  function followPosition() {
    if (map.hasLayer(vehicle)) {
      map.setView(vehicle.getLatLng(), map.getZoom() ?? 16, {animate: false});
    }
  }

  function overview() {
    const end = destination.getLatLng();
    const start = map.hasLayer(vehicle) ? vehicle.getLatLng() : routePoints[0];
    const angle = routeUpAngle(map.project(end, 0).subtract(map.project(start, 0)));
    map.setBearing?.(angle * 180 / Math.PI);
    const bearing = (map.getBearing?.() || 0) * Math.PI / 180;
    const points = [...routePoints, start, end].map((point) => rotatePoint(L, map.project(point, 0), bearing));
    const bounds = L.bounds(points);
    const size = map.getSize();
    const area = L.point(Math.max(1, size.x - 48), Math.max(1, size.y - 164));
    const extent = bounds.getSize();
    const scale = Math.min(area.x / extent.x, area.y / extent.y);
    const zoom = Math.max(map.getMinZoom(), Math.min(18, Math.floor(map.getScaleZoom(scale, 0))));
    const center = bounds.getCenter().add([0, 22 / map.getZoomScale(zoom, 0)]);
    map.setView(map.unproject(rotatePoint(L, center, -bearing), 0), zoom, {animate: false});
  }

  function updateView(action) {
    applyingView = true;
    try { action(); } finally { applyingView = false; }
  }

  new target.ResizeObserver(() => {
    if (!map || element.hidden || surface.hidden) return;
    updateView(() => {
      map.invalidateSize();
      if (view === "follow") follow();
      if (view === "position") followPosition();
      if (view === "overview") overview();
    });
  }).observe(element);
  element.addEventListener("click", (event) => event.stopPropagation());
  controls.addEventListener("click", (event) => {
    switch (event.target.closest("[data-map-zoom]")?.dataset.mapZoom) {
      case "in": setViewMode("manual"); map?.zoomIn(); break;
      case "out": setViewMode("manual"); map?.zoomOut(); break;
      case "fit": setViewMode("fit"); updateView(fit); break;
      case "overview": setViewMode("overview"); updateView(overview); break;
      case "locate":
        if (!map.hasLayer(vehicle)) break;
        setViewMode(navigating ? "follow" : "position");
        updateView(navigating ? follow : followPosition);
        break;
    }
  });
  layerSelect.addEventListener("change", () => {
    selection = layerSelect.value;
    try { target.localStorage.setItem(BASEMAP_KEY, selection); } catch (_) {}
    setBasemap();
  });

  return {
    show(geometry, position, {fitView, navigating: active}) {
      element.hidden = controls.hidden = !geometry;
      surface.toggleAttribute("data-map-visible", Boolean(geometry));
      if (!geometry) {
        direction.hidden = true;
        tileStatus.hidden = true;
        return;
      }
      const {roads = [], lanes = [], oemLanes = [], routes = [], origin, destination: requestedEnd} = geometry;
      const useLocal = roads.length > 0 && !origin && !oemLanes.length && !position && !routes.length;
      const firstView = !map || useLocal !== local;
      if (firstView) open(useLocal);
      const geometryChanged = lastGeometry !== geometry;
      const routeChanged = lastGeometry?.routes?.[0] !== routes[0]
        || lastGeometry?.destination?.join(",") !== requestedEnd?.join(",");
      if (geometryChanged) {
        const roadPoint = origin ? (point) => latLng(unprojectOemPoint(point, origin)) : latLng;
        const displayedRoutes = routes.map((path) => path.map(geographicPoint));
        lines[0].setLatLngs(origin || useLocal ? roads.map((path) => path.map(roadPoint)) : []);
        lines[1].setLatLngs(lanes.length ? lanes.map((path) => path.map(geographicPoint))
          : oemLanes.map((path) => path.map(latLng)));
        lines[2].setLatLngs(displayedRoutes);
        routePoints = displayedRoutes[0] || [];
        const end = requestedEnd ? geographicPoint(requestedEnd) : routePoints.at(-1);
        if (end && (active || requestedEnd)) {
          destination.setLatLng(end);
          if (!map.hasLayer(destination)) destination.addTo(map);
        } else {
          destination.remove();
        }
        lastGeometry = geometry;
      }
      const positionKey = position?.join(",");
      const positionChanged = lastPosition !== positionKey;
      if (positionChanged) {
        if (position) {
          vehicle.setLatLng(geographicPoint(position));
          if (!map.hasLayer(vehicle)) vehicle.addTo(map);
        } else {
          vehicle.remove();
        }
        lastPosition = positionKey;
      }
      const navigationChanged = navigating !== active;
      navigating = active;
      fitButton.hidden = navigating;
      overviewButton.hidden = !navigating;
      locateButton.disabled = !map.hasLayer(vehicle);
      if (firstView || navigationChanged || fitView) {
        setViewMode(navigating ? "follow" : position && !routes.length ? "position" : "fit");
        updateView(() => {
          if (navigating && map.hasLayer(vehicle)) follow();
          else if (view === "position") followPosition();
          else fit();
        });
      } else if (view === "follow" && (positionChanged || geometryChanged)) {
        updateView(follow);
      } else if (view === "position" && positionChanged) {
        updateView(followPosition);
      } else if (view === "overview" && (routeChanged || positionChanged)) {
        updateView(overview);
      }
    },
  };
}
