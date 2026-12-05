const SOURCE_KEY = "carrot.navigation.source";
const SOURCES = ["auto", "byd", "phone"];
const MAX_FRAME_AGE_MS = 10_000;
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

export function phoneGeometry(state) {
  if (!state?.connected || !state.route?.meta?.present
      || !state.navigationStatus?.routePresent) return null;
  const route = line(state.route.polyline);
  if (route.length < 2) return null;
  return {lanes: [], routes: [route],
    position: state.vehicle?.meta?.present ? coordinates(state.vehicle) : null};
}

export function visibleSource(mode, video, byd, phone, phoneActive = false) {
  if (mode !== "byd" && video) return "phone-video";
  if (mode !== "phone" && byd) return "byd-map";
  if (mode !== "byd" && phone) return "phone-route";
  if (mode === "byd") return "byd-wait";
  return mode === "auto" && !phoneActive ? "auto-wait" : "phone-wait";
}

function drawGeometry(canvas, view, pixelRatio) {
  const {width, height} = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  canvas.width = Math.round(width * pixelRatio);
  canvas.height = Math.round(height * pixelRatio);
  ctx.scale(pixelRatio, pixelRatio);
  ctx.clearRect(0, 0, width, height);
  const paths = [...view.lanes, ...view.routes];
  const [lon, lat] = paths[0][0];
  const ratio = Math.max(0.01, Math.cos(lat * Math.PI / 180));
  const project = ([x, y]) => [(((x - lon + 540) % 360) - 180) * ratio, lat - y];
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const path of paths) {
    for (const point of path) {
      const [x, y] = project(point);
      minX = Math.min(x, minX);
      maxX = Math.max(x, maxX);
      minY = Math.min(y, minY);
      maxY = Math.max(y, maxY);
    }
  }
  const margin = Math.min(42, width * .12, height * .12);
  const scale = Math.min((width - 2 * margin) / Math.max(maxX - minX, .0001),
    (height - 2 * margin) / Math.max(maxY - minY, .0001));
  const toCanvas = (point) => {
    const [x, y] = project(point);
    return [width / 2 + scale * (x - (minX + maxX) / 2),
      height / 2 + scale * (y - (minY + maxY) / 2)];
  };
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  for (const [lines, color, weight] of [[view.lanes, "#7d99a6", 2], [view.routes, "#53c4ff", 4]]) {
    ctx.strokeStyle = color;
    ctx.lineWidth = weight;
    for (const path of lines) {
      ctx.beginPath();
      ctx.moveTo(...toCanvas(path[0]));
      for (const point of path.slice(1)) ctx.lineTo(...toCanvas(point));
      ctx.stroke();
    }
  }
  if (view.position) {
    const [x, y] = toCanvas(view.position);
    ctx.beginPath();
    ctx.arc(x, y, 5, 0, 2 * Math.PI);
    ctx.fillStyle = "#f6c36b";
    ctx.fill();
  }
}

export function createNavigationSources(pane, target) {
  const select = pane.querySelector?.("[data-navi-source]");
  const surface = pane.querySelector?.("[data-navi-geometry]");
  if (!select || !surface) return null;
  const canvas = surface.querySelector("canvas");
  const label = surface.querySelector("[data-navi-geometry-label]");
  let mode = "auto", data = null, lastRead = -Infinity, busy = false;
  let state = null, lastGeometry = null, lastSize = "";
  let bydStatus = "checking";
  let showsSurface = false;
  let input = {};
  try {
    const saved = target.localStorage.getItem(SOURCE_KEY);
    if (SOURCES.includes(saved)) mode = saved;
  } catch (_) {}
  select.value = mode;

  function render() {
    const byd = bydGeometry(data);
    const phone = input.phoneFresh ? phoneGeometry(state) : null;
    const source = visibleSource(mode, input.video, byd, phone, input.phoneActive);
    pane.dataset.naviSource = source;
    const geometry = source === "byd-map" ? byd : source === "phone-route" ? phone : null;
    showsSurface = Boolean(input.visible && (geometry || source === "byd-wait" || source === "auto-wait"));
    surface.hidden = !showsSurface;
    canvas.hidden = !geometry;
    if (surface.hidden) {
      lastGeometry = null;
      return;
    }
    const translate = (key, fallback) => target.getUIText?.(key, fallback) || fallback;
    let message;
    if (source === "byd-map") {
      message = byd.lanes.length ? translate("web_navi_byd", "原车高精地图")
        : translate("web_navi_byd_route", "原车路线");
    } else if (source === "phone-route") {
      message = translate("web_navi_phone_route", "Carrot Navi 路线");
    } else {
      const bydMessage = translate(...BYD_STATUS_MESSAGES[bydStatus]);
      message = source === "auto-wait"
        ? bydMessage + "\n" + translate("web_navi_phone_disconnected", "Carrot Navi 手机未连接")
        : bydMessage;
    }
    if (label.textContent !== message) label.textContent = message;
    if (geometry) {
      const size = canvas.clientWidth + "x" + canvas.clientHeight;
      const frame = source === "byd-map" ? data : state;
      if (frame !== lastGeometry || size !== lastSize) {
        drawGeometry(canvas, geometry, Math.min(target.devicePixelRatio || 1, 2));
        lastGeometry = frame;
        lastSize = size;
      }
    } else {
      lastGeometry = null;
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
    } finally {
      busy = false;
      render();
    }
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
  }

  return {
    update,
    setPhoneState(next) { state = next; },
    get phoneAllowed() { return mode !== "byd"; },
    get showsSurface() { return showsSurface; },
    onChange(callback) { select.addEventListener("change", callback); },
  };
}
