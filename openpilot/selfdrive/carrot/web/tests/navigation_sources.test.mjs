import assert from "node:assert/strict";
import test from "node:test";
import {bydGeometry, bydRoadCache, createNavigationSources, freshBenchFix, phoneGeometry, visibleSource} from "../src/features/drive/contents/carrot_navi/navigation_sources.js";
import {projectOemPoint, unprojectOemPoint, wgs84ToGcj02} from "../src/features/drive/contents/carrot_navi/navigation_coordinates.js";

test("automatic navigation prefers mobile video, then OEM geometry, then mobile route", () => {
  assert.equal(visibleSource("auto", true, {}, {}), "phone-video");
  assert.equal(visibleSource("auto", false, {}, {}), "byd-map");
  assert.equal(visibleSource("auto", false, null, {}), "phone-route");
  assert.equal(visibleSource("byd", true, null, {}), "byd-wait");
  assert.equal(visibleSource("phone", false, {}, {}), "phone-route");
  assert.equal(visibleSource("auto", false, null, null), "auto-wait");
  assert.equal(visibleSource("auto", false, null, null, true), "phone-wait");
});

test("missing OEM feed and disconnected phone replace the automatic preparing screen", async () => {
  const select = {addEventListener() {}};
  const label = {};
  const map = {};
  const surface = {querySelector: (selector) => selector === "[data-navi-map]" ? map : label};
  const pane = {
    dataset: {},
    querySelector: (selector) => selector === "[data-navi-source]" ? select : surface,
  };
  const sources = createNavigationSources(pane, {
    localStorage: {getItem: () => "auto"},
    performance: {now: () => 1},
    fetch: async () => ({ok: false, status: 404}),
    AbortSignal,
  });
  sources.update({visible: true, phoneActive: false});
  assert.equal(pane.dataset.naviSource, "auto-wait");
  assert.equal(sources.showsSurface, true);
  await new Promise(setImmediate);
  assert.equal(label.textContent, "原车高精地图未接入\nCarrot Navi 手机未连接");
  assert.equal(map.hidden, true);
  sources.update({visible: true, phoneActive: true});
  assert.equal(pane.dataset.naviSource, "phone-wait");
  assert.equal(sources.showsSurface, false);
});

test("OEM geometry accepts fresh, drawable lane data only", () => {
  const map = {type: "FeatureCollection", updatedAtMs: 20_000, features: [
    {properties: {kind: "lane"}, geometry: {type: "LineString", coordinates: [[116, 39], [116.001, 39.001]]}},
  ]};
  assert.equal(bydGeometry(map, 21_000).lanes.length, 1);
  assert.equal(bydGeometry(map, 31_000), null);
  assert.equal(bydGeometry({...map, features: []}, 21_000), null);
});

test("the existing phone route payload renders only while connected with a route", () => {
  const state = {connected: true, route: {meta: {present: true}, polyline: [
    {longitude: 116, latitude: 39}, {longitude: 116.001, latitude: 39.001},
  ]}, navigationStatus: {routePresent: true}};
  assert.deepEqual(phoneGeometry(state).routes, [[[116, 39], [116.001, 39.001]]]);
  assert.equal(phoneGeometry({...state, connected: false}), null);
});

test("cached OEM road centerlines have no vehicle position and preserve live source priority", () => {
  const roads = [[[0, 0], [35, -24]]];
  const cache = bydRoadCache({coordinateSpace: "local-metres", roads, position: [0, 0]});
  assert.deepEqual(cache, {roads, lanes: [], routes: [], position: null});
  assert.equal(bydRoadCache({roads}), null);
  assert.equal(bydRoadCache({coordinateSpace: "local-metres", roads: [[[0, 0], [Infinity, 0]]]}), null);
  assert.equal(visibleSource("auto", false, null, null, false, cache), "byd-road-map");
  assert.equal(visibleSource("auto", false, null, {}, true, cache), "phone-route");
  assert.equal(visibleSource("auto", false, {}, null, false, cache), "byd-map");
  assert.equal(visibleSource("byd", true, null, {}, true, cache), "byd-road-map");
  assert.equal(visibleSource("phone", false, null, null, false, cache), "phone-wait");
});

test("vehicle and WGS84 route points project into the GCJ-02 OEM frame", () => {
  const point = [116.4, 39.9];
  const origin = wgs84ToGcj02(...point);
  assert.ok(Math.abs(origin[0] - 116.4062427849) < 1e-7);
  assert.ok(Math.abs(origin[1] - 39.9014035298) < 1e-7);
  assert.deepEqual(projectOemPoint(point, origin), [0, 0]);
  assert.ok(projectOemPoint([116.401, 39.9], origin)[0] > 80);
  const nearby = [116.401, 39.902];
  const projected = projectOemPoint(nearby, origin);
  const restored = unprojectOemPoint(projected, origin);
  assert.ok(Math.hypot(...restored.map((value, i) => value - wgs84ToGcj02(...nearby)[i])) < 1e-9);
  const live = {position: point, stampMs: 10_000};
  assert.deepEqual(freshBenchFix(live, 14_999), live);
  assert.equal(freshBenchFix(live, 15_001), null);
  assert.equal(freshBenchFix(live, 8_999), null);
});
