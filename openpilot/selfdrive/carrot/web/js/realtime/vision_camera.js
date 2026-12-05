(function () {
  const CAMERA_LABELS = {
    road: "前视",
    driver: "驾驶员",
    wideRoad: "广角",
  };

  function createSwitcher({ getCamera, setCamera, connect }) {
    return async function switchCamera(nextCamera) {
      const previousCamera = getCamera() || "road";
      if (nextCamera === previousCamera) return;

      setCamera(nextCamera);
      let switchError;
      try {
        const connected = await connect({ force: true, recover: false });
        if (connected !== true) throw new Error(`无法切换到 ${nextCamera}`);
        return;
      } catch (error) {
        switchError = error;
      }

      setCamera(previousCamera);
      try {
        const restored = await connect({ force: true, recover: false });
        if (restored !== true) throw new Error(`无法恢复 ${previousCamera}`);
      } catch (restoreError) {
        switchError.restoreError = restoreError;
      }
      throw switchError;
    };
  }

  function getWideProjection(calibration, videoWidth, videoHeight) {
    const wide = calibration?.cams?.find((cam) => cam.id === 1);
    const matrix = calibration?.wideCameraFromCalib;
    if (!wide?.valid || matrix?.length !== 9 || !matrix.every(Number.isFinite)
        || ![wide.width, wide.height, wide.fx, wide.fy, videoWidth, videoHeight]
          .every((value) => Number.isFinite(value) && value > 0)
        || ![wide.cx, wide.cy].every(Number.isFinite)) return null;
    const sx = videoWidth / wide.width;
    const sy = videoHeight / wide.height;
    if (Math.abs(videoHeight - wide.height * sx) > 1) return null;
    return {
      intrinsics: [[wide.fx * sx, 0, wide.cx * sx], [0, wide.fy * sy, wide.cy * sy], [0, 0, 1]],
      rotation: [matrix.slice(0, 3), matrix.slice(3, 6), matrix.slice(6, 9)],
    };
  }

  function getOemProjection(profiles, camera, videoWidth, videoHeight) {
    const profile = (camera === "road" || camera === "wideRoad") && profiles?.[camera];
    if (!profile || videoWidth !== 1928 || videoHeight !== 1208) return null;
    const { rotation, translation, fx, fy, cx, cy, distortion } = profile;
    const intrinsics = [[fx, 0, cx - 956], [0, fy, cy - 476], [0, 0, 1]];
    const project = (x, y, z) => {
      const u = rotation[0][0] * x + rotation[0][1] * y + rotation[0][2] * z + translation[0];
      const v = rotation[1][0] * x + rotation[1][1] * y + rotation[1][2] * z + translation[1];
      const depth = rotation[2][0] * x + rotation[2][1] * y + rotation[2][2] * z + translation[2];
      if (!(depth > 1e-3)) return null;
      const r = Math.hypot(u, v);
      const theta = Math.atan2(r, depth);
      const t2 = theta * theta;
      const [k2, k3, k4, k5] = distortion;
      const scale = r ? theta * (1 + t2 * (k2 + t2 * (k3 + t2 * (k4 + t2 * k5)))) / r : 0;
      return { x: intrinsics[0][2] + fx * u * scale, y: intrinsics[1][2] + fy * v * scale };
    };
    return { intrinsics, rotation, project, height: profile.height };
  }

  function updateOverlayHint(hint, camera, projection, synchronized) {
    if (!hint) return;
    let message = "";
    if (camera === "wideRoad") {
      if (!projection) message = "缺少与视频匹配的已验证广角标定，暂不显示轨迹";
      else if (!synchronized) message = "广角帧尚未可靠同步，暂不显示轨迹";
    }
    if (hint.textContent !== message) hint.textContent = message;
    hint.hidden = !message;
  }

  function create({ button, menu, stage, document, fetch, switchCamera, onError, onSwitchSettled }) {
    let cameras = [];
    let switching = false;

    function close() {
      menu.hidden = true;
    }

    function reportError(error) {
      onError?.(error);
    }

    async function open() {
      if (!menu.hidden) {
        close();
        return;
      }
      button.disabled = true;
      try {
        const response = await fetch("/cameras");
        const payload = await response.json();
        if (!response.ok) throw new Error(payload?.error || `HTTP ${response.status}`);
        cameras = Array.isArray(payload?.cameras) ? payload.cameras.filter((camera) => CAMERA_LABELS[camera]) : [];
        if (!cameras.length) throw new Error("没有可用摄像头");

        const options = cameras.map((camera) => {
          const option = document.createElement("button");
          option.type = "button";
          option.className = "carrot-stage__cameraOption";
          option.dataset.camera = camera;
          option.textContent = CAMERA_LABELS[camera];
          option.setAttribute("role", "menuitem");
          option.addEventListener("click", () => select(camera));
          return option;
        });
        menu.replaceChildren(...options);
        menu.hidden = false;
      } catch (error) {
        close();
        reportError(error);
      } finally {
        button.disabled = switching;
      }
    }

    async function select(camera) {
      if (switching || !cameras.includes(camera)) return;
      switching = true;
      stage.dataset.cameraSwitching = "true";
      button.disabled = true;
      for (const option of menu.children) option.disabled = true;
      try {
        await switchCamera(camera);
        stage.dataset.camera = camera;
        button.textContent = CAMERA_LABELS[camera] || camera;
        close();
      } catch (error) {
        reportError(error);
      } finally {
        switching = false;
        delete stage.dataset.cameraSwitching;
        button.disabled = false;
        for (const option of menu.children) option.disabled = false;
        onSwitchSettled?.();
      }
    }

    button.addEventListener("click", open);
    return { open, select, close };
  }

  let oemProfiles;
  window.CarrotVisionCamera = {
    create, createSwitcher, getWideProjection, getOemProjection, updateOverlayHint,
    getBydProjection: (camera, width, height) => getOemProjection(oemProfiles, camera, width, height),
  };
  if (typeof window.fetch === "function" && typeof document.getElementById === "function") {
    window.fetch("/camera-projection").then((response) => response.ok ? response.json() : null).then((profiles) => {
      oemProfiles = profiles;
      if (profiles) window.HomeDrive?.requestRender?.({ force: true });
    }).catch(() => {});
  }

  if (typeof document.getElementById === "function") {
    const button = document.getElementById("btnCameraSwitch");
    const menu = document.getElementById("carrotCameraMenu");
    const stage = document.getElementById("carrotStage");
    const rtc = window.CarrotVisionRtc;
    if (button && menu && stage && rtc?.getCamera && rtc?.setCamera && rtc?.connectOnce) {
      const switchCamera = createSwitcher({
        getCamera: rtc.getCamera,
        setCamera: rtc.setCamera,
        connect: rtc.connectOnce,
      });
      create({
        button,
        menu,
        stage,
        document,
        fetch: window.fetch.bind(window),
        switchCamera,
        onSwitchSettled: () => window.HomeDrive?.requestRender?.({ force: true }),
        onError: (error) => {
          const message = error?.message || String(error);
          window.showAppToast?.(`摄像头操作失败：${message}`, { tone: "error" });
        },
      });
    }
  }
})();
