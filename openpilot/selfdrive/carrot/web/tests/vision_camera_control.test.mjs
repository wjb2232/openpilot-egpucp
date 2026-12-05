import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import vm from "node:vm";

const cameraSource = await readFile(
  new URL("../js/realtime/vision_camera.js", import.meta.url),
  "utf8",
).catch(() => "");
const visionRtcSource = await readFile(
  new URL("../js/realtime/vision_rtc.js", import.meta.url),
  "utf8",
);
const indexSource = await readFile(new URL("../index.html", import.meta.url), "utf8");

function loadCameraModule() {
  const window = {};
  const document = {
    createElement() {
      return createElement();
    },
  };
  const context = vm.createContext({ window, document, console, CustomEvent: class CustomEvent {} });
  vm.runInContext(cameraSource, context, { filename: "vision_camera.js" });
  return { window, document };
}

function createElement() {
  const listeners = new Map();
  return {
    children: [],
    dataset: {},
    disabled: false,
    hidden: true,
    textContent: "",
    classList: { add() {}, remove() {}, toggle() {} },
    addEventListener(type, listener) { listeners.set(type, listener); },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    setAttribute() {},
    async click() { await listeners.get("click")?.(); },
  };
}

function createUiHarness(overrides = {}) {
  const { window, document } = loadCameraModule();
  assert.equal(typeof window.CarrotVisionCamera?.create, "function");
  const elements = {
    button: createElement(),
    menu: createElement(),
    stage: createElement(),
  };
  const fetch = overrides.fetch || (async () => ({
    ok: true,
    json: async () => ({ cameras: ["road", "wideRoad"] }),
  }));
  const switchCamera = overrides.switchCamera || (async () => {});
  const errors = [];
  const controller = window.CarrotVisionCamera.create({
    ...elements,
    document,
    fetch,
    switchCamera,
    onError: (error) => errors.push(error),
  });
  return { controller, elements, errors, switchCamera };
}

test("camera menu lists only streams reported by the device", async () => {
  const requests = [];
  const { controller, elements } = createUiHarness({
    fetch: async (url) => {
      requests.push(url);
      return { ok: true, json: async () => ({ cameras: ["road", "wideRoad"] }) };
    },
  });

  await controller.open();

  assert.deepEqual(requests, ["/cameras"]);
  assert.deepEqual(elements.menu.children.map((option) => option.dataset.camera), ["road", "wideRoad"]);
  assert.deepEqual(elements.menu.children.map((option) => option.textContent), ["前视", "广角"]);
  assert.equal(elements.menu.hidden, false);
});

test("selecting a camera switches once and updates the active overlay policy", async () => {
  const switches = [];
  const { controller, elements } = createUiHarness({
    switchCamera: async (camera) => { switches.push(camera); },
  });
  await controller.open();

  const options = elements.menu.children;
  elements.menu.children = { [Symbol.iterator]: () => options.values() };
  await options[1].click();

  assert.deepEqual(switches, ["wideRoad"]);
  assert.equal(elements.stage.dataset.camera, "wideRoad");
  assert.equal(elements.menu.hidden, true);
  assert.equal(elements.button.disabled, false);
});

test("the stage blocks overlays while switching and keeps the previous camera on failure", async () => {
  let rejectSwitch;
  const { controller, elements } = createUiHarness({
    switchCamera: () => new Promise((_resolve, reject) => { rejectSwitch = reject; }),
  });
  elements.stage.dataset.camera = "road";
  await controller.open();
  const pending = controller.select("wideRoad");
  assert.equal(elements.stage.dataset.cameraSwitching, "true");
  assert.equal(elements.stage.dataset.camera, "road");
  rejectSwitch(new Error("track unavailable"));
  await pending;
  assert.equal(elements.stage.dataset.cameraSwitching, undefined);
  assert.equal(elements.stage.dataset.camera, "road");
});

test("factory wide calibration does not authorize a trajectory", () => {
  const { window } = loadCameraModule();
  const hint = createElement();
  const calibration = { calibGateway: { cams: [{ id: 1, valid: true, extrinsicValid: true, source: "factory" }] } };
  const projection = window.CarrotVisionCamera.getWideProjection(calibration, 1920, 1080);
  window.CarrotVisionCamera.updateOverlayHint(hint, "wideRoad", projection);
  assert.equal(hint.hidden, false);
  assert.match(hint.textContent, /已验证广角标定/);
});

test("verified wide calibration without frame sync still does not authorize a trajectory", () => {
  const { window } = loadCameraModule();
  const hint = createElement();
  const calibration = {
    cams: [{ id: 1, valid: true, width: 1928, height: 1208, fx: 700, fy: 710, cx: 952, cy: 595 }],
    wideCameraFromCalib: [0, 1, 0, 0, 0, 1, 1, 0, 0],
  };
  const projection = window.CarrotVisionCamera.getWideProjection(calibration, 1928, 1208);
  window.CarrotVisionCamera.updateOverlayHint(hint, "wideRoad", projection);
  assert.equal(hint.hidden, false);
  assert.match(hint.textContent, /广角帧尚未可靠同步/);
  window.CarrotVisionCamera.updateOverlayHint(hint, "road", calibration);
  assert.equal(hint.hidden, true);
  window.CarrotVisionCamera.updateOverlayHint(hint, "driver", calibration);
  assert.equal(hint.hidden, true);
});

test("calibrated and synchronized wide video uses its own non-centered intrinsics", () => {
  const { window } = loadCameraModule();
  const hint = createElement();
  const calibration = {
    cams: [{ id: 1, valid: true, width: 1920, height: 1080, fx: 700, fy: 710, cx: 930, cy: 518 }],
    wideCameraFromCalib: [0, 1, 0, 0, 0, 1, 1, 0, 0],
  };
  const projection = window.CarrotVisionCamera.getWideProjection(calibration, 960, 540);
  assert.equal(projection.intrinsics[0][2], 465);
  assert.equal(projection.intrinsics[1][2], 259);
  assert.equal(projection.rotation[2][0], 1);
  assert.equal(window.CarrotVisionCamera.getWideProjection(calibration, 1280, 960), null);
  window.CarrotVisionCamera.updateOverlayHint(hint, "wideRoad", projection, true);
  assert.equal(hint.hidden, true);
});

test("OEM projection uses the camera crop and excludes the driver", () => {
  const { window } = loadCameraModule();
  const camera = window.CarrotVisionCamera;
  const profile = { fx: 1855, fy: 1855, cx: 1919, cy: 1076, distortion: [0, 0, 0, 0],
    rotation: [[0, 1, 0], [0, 0, 1], [1, 0, 0]], translation: [0, 0, 0] };
  const profiles = { road: { ...profile, fx: 7412 }, wideRoad: profile };
  const wide = camera.getOemProjection(profiles, "wideRoad", 1928, 1208);
  const narrow = camera.getOemProjection(profiles, "road", 1928, 1208);
  assert.equal(wide.project(10, 0, 0).x, 963);
  assert.equal(wide.project(10, 0, 0).y, 600);
  assert.ok(Math.abs(wide.project(10, 2, 0).x - (963 + 1855 * Math.atan(0.2))) < 1e-9);
  assert.ok(narrow.project(10, 2, 0).x > wide.project(10, 2, 0).x);
  assert.equal(wide.project(-1, 0, 0), null);
  assert.equal(camera.getOemProjection(profiles, "driver", 1928, 1208), null);
  assert.equal(camera.getOemProjection(profiles, "wideRoad", 1920, 1080), null);
});

test("wide synchronization rejects narrow frame collisions and clears on camera changes", async () => {
  const source = await readFile(new URL("../js/realtime/vision_raw.js", import.meta.url), "utf8");
  let camera = "wideRoad";
  const window = { CarrotVisionRtc: { getCamera: () => camera } };
  const context = vm.createContext({ window, emitCarrotRenderRequest() {} });
  vm.runInContext(source, context);
  const sync = window.CarrotVisionFrameSync;
  const remember = (model) => context.rememberModelFrame(model);
  const exact = { frameId: 410, wideFrameId: 7, wideTimestampEof: 5_000_000_000 };
  remember({ frameId: 7, frameIdExtra: 7 });
  remember({ frameId: 409, wideFrameId: 7, wideTimestampEof: 4_999_000_000 });
  sync.notePresentedVideoFrame({ mediaTime: 0.35 });
  assert.equal(sync.selectModel("wideRoad"), null);
  sync.notePresentedVideoFrame({ rtpTimestamp: 70 });
  sync.noteRtpFrameMapping(70, 7, 5_000_000_000);
  assert.equal(sync.selectModel("wideRoad"), null);
  remember(exact);
  assert.equal(sync.selectModel("wideRoad"), exact);
  sync.noteRtpFrameMapping(71, 8, 5_033_000_000);
  sync.notePresentedVideoFrame({ rtpTimestamp: 71 });
  assert.equal(sync.selectModel("wideRoad"), exact);
  sync.notePresentedVideoFrame({ rtpTimestamp: 72 });
  assert.equal(sync.selectModel("wideRoad"), null);
  sync.reset();
  camera = "road";
  sync.noteRtpFrameMapping(70, 7);
  sync.notePresentedVideoFrame({ rtpTimestamp: 70 });
  assert.equal(sync.selectModel("wideRoad"), null);
});

test("failed target negotiation restores the previous camera without target retries", async () => {
  const { window } = loadCameraModule();
  assert.equal(typeof window.CarrotVisionCamera?.createSwitcher, "function");
  let camera = "road";
  const attempts = [];
  const switchCamera = window.CarrotVisionCamera.createSwitcher({
    getCamera: () => camera,
    setCamera: (value) => { camera = value; },
    connect: async (options) => {
      attempts.push({ camera, options });
      return camera === "road";
    },
  });

  await assert.rejects(switchCamera("wideRoad"), /wideRoad/);

  assert.equal(camera, "road");
  assert.deepEqual(attempts.map((attempt) => attempt.camera), ["wideRoad", "road"]);
  assert.ok(attempts.every((attempt) => attempt.options.force === true));
  assert.ok(attempts.every((attempt) => attempt.options.recover === false));
});

test("camera discovery failures are surfaced and keep the current camera", async () => {
  const switches = [];
  const { controller, elements, errors } = createUiHarness({
    fetch: async () => { throw new Error("discovery unavailable"); },
    switchCamera: async (camera) => { switches.push(camera); },
  });

  await controller.open();

  assert.deepEqual(switches, []);
  assert.equal(errors.length, 1);
  assert.match(errors[0].message, /discovery unavailable/);
  assert.equal(elements.menu.hidden, true);
  assert.equal(elements.button.disabled, false);
});

function createRtcHarness(fetch, { expediteFrameTimeout = false } = {}) {
  class AbortError extends Error {
    constructor(message = "aborted") {
      super(message);
      this.name = "AbortError";
    }
  }
  const transactionApi = {
    AbortError,
    abortCode: "vision-connection-aborted",
    create() {
      let current = null;
      let generation = 0;
      return {
        begin({ attemptId }) {
          if (current) current.controller.abort();
          current = { attemptId, generation: ++generation, controller: new AbortController() };
          current.signal = current.controller.signal;
          return current;
        },
        assertCurrent(transaction, message = "stale transaction") {
          if (current !== transaction) throw new AbortError(message);
        },
        cancel(_reason, transaction = null) {
          if (!transaction || current === transaction) {
            current?.controller.abort();
            current = null;
          }
        },
        current: () => current,
        isCurrent: (transaction) => current === transaction,
        markActive() {},
        matches(transaction, expected) {
          return current === transaction
            && transaction.generation === expected.generation
            && transaction.attemptId === expected.attemptId;
        },
        snapshot: () => ({}),
      };
    },
  };
  const video = new EventTarget();
  let stream = null;
  Object.assign(video, { readyState: 0, videoWidth: 0, videoHeight: 0, play: async () => {} });
  Object.defineProperty(video, "srcObject", {
    get: () => stream,
    set(value) { stream = value; video.readyState = 0; },
  });
  const stageClasses = new Set();
  const stage = { classList: {
    contains: (value) => stageClasses.has(value),
    toggle: (value, enabled) => enabled ? stageClasses.add(value) : stageClasses.delete(value),
  } };
  const hold = { width: 1280, height: 720, getContext: () => ({ clearRect() {}, drawImage() {} }) };
  const elements = { carrotRoadVideo: video, carrotStage: stage, carrotLastFrameCanvas: hold };
  const document = {
    hidden: false,
    getElementById: (id) => elements[id] || null,
  };
  const window = {
    CarrotVisionPhase: {
      BUSY: "busy", FIRST_FRAME_WAITING: "first-frame", READY: "ready", RECOVERING: "recovering",
      RTC_CONNECTING: "rtc-connecting", TRACK_WAITING: "track-waiting",
    },
    CarrotVisionState: {},
    CarrotVisionSetPhase() {},
    CarrotVisionSetState() {},
    DriveVisionConnectionTransactions: transactionApi,
    dispatchEvent() {},
  };
  class FakePeerConnection {
    constructor() {
      this.connectionState = "new";
      this.iceConnectionState = "new";
      this.iceGatheringState = "complete";
      this.localDescription = null;
    }
    addEventListener() {}
    removeEventListener() {}
    addTransceiver() {}
    close() { this.connectionState = "closed"; }
    createDataChannel() { return {}; }
    async createOffer() { return { type: "offer", sdp: "offer" }; }
    async setLocalDescription(offer) { this.localDescription = offer; }
    async setRemoteDescription() {
      this.connectionState = "connected";
      const track = Object.assign(new EventTarget(), { kind: "video", readyState: "live" });
      this.ontrack({ track, streams: [{ getVideoTracks: () => [track] }] });
    }
  }
  const context = vm.createContext({
    window,
    document,
    console,
    AbortController,
    ArrayBuffer,
    Blob,
    CustomEvent: class CustomEvent {},
    DataView,
    MediaStream: class MediaStream {},
    RTCPeerConnection: FakePeerConnection,
    fetch,
    setTimeout: (callback, delay) => setTimeout(callback, expediteFrameTimeout && delay >= 3000 ? 30 : delay),
    clearTimeout,
    setInterval,
    clearInterval,
    shouldRunCarrotVisionRealtime: () => true,
    isCarrotPageVisible: () => true,
    getUIText: (_key, fallback) => fallback,
    requestCarrotVisionRender() {},
    emitCarrotRenderRequest() {},
  });
  vm.runInContext(visionRtcSource, context, { filename: "vision_rtc.js" });
  return {
    rtc: window.CarrotVisionRtc,
    get held() { return stageClasses.has("is-video-held"); },
    frame() {
      Object.assign(video, { readyState: 2, videoWidth: 1280, videoHeight: 720 });
      video.dispatchEvent(new Event("loadeddata"));
    },
    cleanup() { return window.CarrotVisionRtc.disconnect(); },
  };
}

test("real RTC negotiation requests the selected camera", async () => {
  const bodies = [];
  const harness = createRtcHarness(async (_url, options) => {
    bodies.push(JSON.parse(options.body));
    return { ok: true, status: 200, text: async () => JSON.stringify({ type: "answer", sdp: "answer" }) };
  });
  try {
    assert.equal(typeof harness.rtc.setCamera, "function");
    assert.equal(typeof harness.rtc.getCamera, "function");
    harness.rtc.setCamera("wideRoad");

    const connected = await harness.rtc.connectOnce({ force: true });

    assert.equal(connected, true);
    assert.equal(harness.rtc.getCamera(), "wideRoad");
    assert.deepEqual(bodies.map((body) => body.cameras), [["wideRoad"]]);
  } finally {
    harness.cleanup();
  }
});

test("manual camera switch holds the old image until the new track has a frame", async () => {
  const harness = createRtcHarness(async () => ({
    ok: true, status: 200, text: async () => JSON.stringify({ type: "answer", sdp: "answer" }),
  }));
  try {
    await harness.rtc.connectOnce({ force: true });
    harness.frame();
    harness.rtc.setCamera("wideRoad");
    let settled = false;
    const switching = harness.rtc.connectOnce({ force: true, recover: false }).then((result) => {
      settled = true;
      return result;
    });
    await new Promise(setImmediate);
    assert.equal(settled, false);
    assert.equal(harness.held, true);
    harness.frame();
    assert.equal(await switching, true);
    assert.equal(harness.held, false);
  } finally {
    await harness.cleanup();
  }
});

test("a track without frames times out and restores the previous camera", async () => {
  const { window } = loadCameraModule();
  const requests = [];
  const harness = createRtcHarness(async (_url, options) => {
    requests.push(JSON.parse(options.body).cameras[0]);
    return { ok: true, status: 200, text: async () => JSON.stringify({ type: "answer", sdp: "answer" }) };
  }, { expediteFrameTimeout: true });
  const switchCamera = window.CarrotVisionCamera.createSwitcher({
    getCamera: harness.rtc.getCamera, setCamera: harness.rtc.setCamera, connect: harness.rtc.connectOnce,
  });
  try {
    await harness.rtc.connectOnce({ force: true });
    harness.frame();
    const switched = assert.rejects(switchCamera("wideRoad"), /wideRoad/);
    await new Promise((resolve) => setTimeout(resolve, 40));
    assert.deepEqual(requests, ["road", "wideRoad", "road"]);
    assert.equal(harness.held, true);
    harness.frame();
    await switched;
    assert.equal(harness.rtc.getCamera(), "road");
    assert.equal(harness.held, false);
  } finally {
    await harness.cleanup();
  }
});

test("manual camera negotiation failure does not schedule target-camera retries", async () => {
  let requests = 0;
  const harness = createRtcHarness(async () => {
    requests += 1;
    return { ok: false, status: 500, text: async () => "encoder unavailable" };
  });
  try {
    assert.equal(typeof harness.rtc.setCamera, "function");
    harness.rtc.setCamera("wideRoad");

    const connected = await harness.rtc.connectOnce({ force: true, recover: false });
    await new Promise((resolve) => setTimeout(resolve, 30));

    assert.equal(connected, false);
    assert.equal(requests, 1);
  } finally {
    harness.cleanup();
  }
});

test("camera control is mounted on the live stage after RTC initializes", () => {
  assert.match(indexSource, /id="carrotStage"[^>]*data-camera="road"/);
  assert.match(indexSource, /id="btnCameraSwitch"/);
  assert.match(indexSource, /id="carrotCameraMenu"[^>]*hidden/);
  const rtcIndex = indexSource.indexOf("/js/realtime/vision_rtc.js");
  const cameraIndex = indexSource.indexOf("/js/realtime/vision_camera.js");
  assert.ok(rtcIndex >= 0);
  assert.ok(cameraIndex > rtcIndex);
});
