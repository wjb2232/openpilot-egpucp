const CACHE_ROOT = "/offline/roadnet";
const SOURCE_ZOOM = 12;
const MAX_CACHED_CHUNKS = 96;
const ROAD_STYLES = [
  ["#687b85", 1.25],
  ["#a4b3ba", 1.65],
  ["#f1ca87", 2.1],
];
export const OFFLINE_ROAD_ATTRIBUTION = '路网 © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>';

export function offlineChunk({x, y, z}) {
  const shift = Math.max(0, z - SOURCE_ZOOM);
  const size = 2 ** shift;
  return {key: `${z - shift}/${Math.floor(x / size)}/${Math.floor(y / size)}`,
    scale: size, left: x % size, top: y % size};
}

export function createOfflineRoadTiles(target) {
  const chunks = new Map();
  let manifestPromise;

  async function loadIndex() {
    try {
      const response = await target.fetch(`${CACHE_ROOT}/index.json`, {signal: target.AbortSignal.timeout(4000)});
      if (response.status === 404) return null;
      if (!response.ok) throw new Error("Road cache index unavailable");
      const {version, keys} = await response.json();
      if (typeof version === "string" && /^[a-z0-9-]+$/.test(version) && Array.isArray(keys)) {
        return {version, keys: new Set(keys)};
      }
      return null;
    } catch (_) {
      manifestPromise = undefined;
      return null;
    }
  }

  async function loadChunk(coords) {
    const location = offlineChunk(coords);
    const index = await (manifestPromise ??= loadIndex());
    if (!index?.keys.has(location.key)) return null;
    let entry = chunks.get(location.key);
    if (entry) chunks.delete(location.key);
    else entry = (async () => {
      try {
        const response = await target.fetch(`${CACHE_ROOT}/${index.version}/${location.key}.json`, {
          signal: target.AbortSignal.timeout(4000),
        });
        if (!response.ok) throw new Error("Road cache tile unavailable");
        const data = await response.json();
        if (data?.roads?.length !== ROAD_STYLES.length || !data.roads.every(Array.isArray)
            || !Array.isArray(data.labels)) throw new Error("Invalid road cache tile");
        return data;
      } catch (_) {
        chunks.delete(location.key);
        return null;
      }
    })();
    chunks.set(location.key, entry);
    if (chunks.size > MAX_CACHED_CHUNKS) chunks.delete(chunks.keys().next().value);
    const data = await entry;
    return data ? {data, ...location} : null;
  }

  function draw(tile, coords, chunk, overlay) {
    const {data, scale, left, top} = chunk;
    const canvas = target.document.createElement("canvas");
    const resolution = Math.min(2, target.devicePixelRatio || 1);
    canvas.width = canvas.height = 256 * resolution;
    canvas.style.width = canvas.style.height = "100%";
    const ctx = canvas.getContext("2d");
    ctx.scale(resolution, resolution);
    const projectX = (x) => x * scale - 256 * left;
    const projectY = (y) => y * scale - 256 * top;
    if (!overlay) {
      ctx.fillStyle = "#20323d";
      ctx.fillRect(0, 0, 256, 256);
    }
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    data.roads.forEach((paths, index) => {
      ctx.beginPath();
      for (const [x0, y0, ...tail] of paths) {
        ctx.moveTo(projectX(x0), projectY(y0));
        for (let i = 0; i < tail.length; i += 2) ctx.lineTo(projectX(tail[i]), projectY(tail[i + 1]));
      }
      const [color, width] = ROAD_STYLES[index];
      ctx.strokeStyle = color;
      ctx.lineWidth = width + Math.max(0, coords.z - 14) * .28;
      ctx.stroke();
    });
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const [x, y, name, minZoom] of data.labels) {
      const px = projectX(x), py = projectY(y);
      if (px < -65 || px > 321 || py < -12 || py > 268 || coords.z < minZoom) continue;
      ctx.font = (minZoom < 10 ? "bold 13px" : "11px") + " sans-serif";
      ctx.strokeStyle = "#17252e";
      ctx.lineWidth = 3;
      ctx.strokeText(name, px, py, 128);
      ctx.fillStyle = "#f0f5f7";
      ctx.fillText(name, px, py, 128);
    }
    tile.append(canvas);
  }

  return {loadChunk, draw};
}

export function cachedTileLayer(L, target, cache, url, options, mode) {
  const Layer = L.GridLayer.extend({
    createTile(coords, done) {
      const tile = target.document.createElement("div");
      const finish = (source, error = null) => {
        if (tile.dataset.cancelled) return;
        tile.dataset.mapSource = source;
        done(error, tile);
      };
      const local = (chunk) => {
        cache.draw(tile, coords, chunk, mode === "overlay");
        finish("offline");
      };
      const online = (fallback) => {
        if (tile.dataset.cancelled) return;
        const image = target.document.createElement("img");
        image.alt = "";
        image.style.width = image.style.height = "100%";
        image.onload = () => finish("online");
        image.onerror = async () => {
          image.remove();
          const chunk = await fallback?.();
          if (tile.dataset.cancelled) return;
          if (chunk) local(chunk);
          else finish("missing", new Error("Online map tile unavailable"));
        };
        image.src = L.Util.template(url, coords);
        tile.append(image);
      };
      if (mode === "imagery") {
        online(() => cache.loadChunk(coords));
      } else {
        cache.loadChunk(coords).then((chunk) => {
          if (tile.dataset.cancelled) return;
          if (chunk) local(chunk);
          else online();
        });
      }
      return tile;
    },
  });
  return new Layer(options).on("tileunload", ({tile}) => {
    tile.dataset.cancelled = "1";
    const image = tile.querySelector("img");
    if (image) image.onload = image.onerror = null;
  });
}
