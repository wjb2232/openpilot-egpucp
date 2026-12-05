import assert from "node:assert/strict";
import test from "node:test";
import {bydGeometry, createNavigationSources, phoneGeometry, visibleSource} from "../src/features/drive/contents/carrot_navi/navigation_sources.js";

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
  const canvas = {};
  const surface = {querySelector: (selector) => selector === "canvas" ? canvas : label};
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
  assert.equal(canvas.hidden, true);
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
