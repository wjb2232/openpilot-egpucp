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

  function create({ button, menu, stage, document, fetch, switchCamera, onError }) {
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
        button.disabled = false;
        for (const option of menu.children) option.disabled = false;
      }
    }

    button.addEventListener("click", open);
    return { open, select, close };
  }

  window.CarrotVisionCamera = { create, createSwitcher };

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
        onError: (error) => {
          const message = error?.message || String(error);
          window.showAppToast?.(`摄像头操作失败：${message}`, { tone: "error" });
        },
      });
    }
  }
})();
