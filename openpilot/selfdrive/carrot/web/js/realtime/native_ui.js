(() => {
  "use strict";

  const select = document.getElementById("carrotPictureSource");
  const panel = document.getElementById("carrotNativeUI");
  const video = document.getElementById("carrotNativeVideo");
  const status = document.getElementById("carrotNativeStatus");
  const retry = document.getElementById("carrotNativeRetry");
  const stage = document.getElementById("carrotStage");
  if (!select || !panel || !video || !status || !retry || !stage) return;
  const canvas = document.createElement("canvas");
  canvas.setAttribute("aria-label", video.getAttribute("aria-label"));
  canvas.hidden = true;
  panel.prepend(canvas);

  const preference = "carrot.drive.pictureSource";
  const nativeSources = ["native", "native-jpeg"];
  try {
    const savedSource = localStorage.getItem(preference);
    if (nativeSources.includes(savedSource)) select.value = savedSource;
  } catch {}

  let session = null;
  let preferJpeg = false;
  let suspended = false;
  let needsRetry = false;
  let reconnectTimer = null;
  const wantsJpeg = () => select.value === "native-jpeg";
  const isSelected = () => nativeSources.includes(select.value) && !window.CarrotVisionReplay?.isActive?.();

  function disconnect() {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
    const previous = session;
    session = null;
    if (previous) {
      clearTimeout(previous.timer);
      previous.abort.abort();
      previous.socket?.close();
      previous.peer?.close();
    }
    video.srcObject = null;
    video.removeAttribute("data-interactive");
    video.hidden = false;
    canvas.hidden = true;
    canvas.removeAttribute("data-interactive");
  }

  function fail(message) {
    disconnect();
    needsRetry = true;
    status.textContent = message;
    retry.hidden = false;
  }

  function reconnect(jpeg, delay = 300, retryBusy = true) {
    disconnect();
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      void connect(jpeg, retryBusy);
    }, delay);
  }

  async function connect(jpeg = wantsJpeg() || preferJpeg, retryBusy = true) {
    status.textContent = jpeg ? "正在通过网页连接原生 UI…" : "正在连接 openpilot 原生 UI…";
    retry.hidden = true;
    const abort = new AbortController();
    const current = { abort };
    session = current;
    const failed = (message) => {
      if (session !== current) return;
      if (jpeg) fail(message);
      else {
        status.textContent = "正在通过网页连接原生 UI…";
        reconnect(true);
      }
    };
    function armTimeout(delay) {
      clearTimeout(current.timer);
      current.timer = setTimeout(() => failed("原生 UI 画面连接超时"), delay);
    }
    armTimeout(jpeg ? 9000 : 4700);
    try {
      let offer = { type: "jpeg", pipelined: true };
      if (!jpeg) {
        const peer = new RTCPeerConnection({ iceServers: [] });
        current.peer = peer;
        const transceiver = peer.addTransceiver("video", { direction: "recvonly" });
        const codecs = RTCRtpReceiver.getCapabilities?.("video")?.codecs.filter(
          (codec) => codec.mimeType.toLowerCase() === "video/h264",
        );
        if (codecs?.length) transceiver.setCodecPreferences?.(codecs);
        const channel = peer.createDataChannel("native-ui-input", { ordered: false, maxRetransmits: 0 });
        current.channel = channel;
        channel.addEventListener("open", () => {
          if (session === current) video.setAttribute("data-interactive", "");
        });
        channel.addEventListener("close", () => {
          if (session === current) video.removeAttribute("data-interactive");
        });
        peer.addEventListener("track", ({ track }) => {
          if (session === current) video.srcObject = new MediaStream([track]);
          track.addEventListener("ended", () => failed("原生 UI 连接已断开"), { once: true });
        });
        video.addEventListener("playing", () => {
          clearTimeout(current.timer);
          status.textContent = "";
        }, { once: true, signal: abort.signal });
        peer.addEventListener("connectionstatechange", () => {
          if (session !== current) return;
          if (["failed", "closed"].includes(peer.connectionState)) failed("原生 UI 连接已断开");
          else if (peer.connectionState === "disconnected") armTimeout(1800);
          else if (peer.connectionState === "connected" && video.currentTime > 0) clearTimeout(current.timer);
        });
        await peer.setLocalDescription(await peer.createOffer());
        await waitIceComplete(peer, 2500, abort.signal);
        if (session !== current) return;
        offer = peer.localDescription;
      }

      const url = new URL("/stream/native-ui", location.href);
      url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(url);
      current.socket = socket;
      const context = canvas.getContext("2d", { alpha: false, desynchronized: true });
      let drawing = Promise.resolve();
      socket.addEventListener("open", () => socket.send(JSON.stringify(offer)));
      socket.addEventListener("message", async ({ data }) => {
        if (session !== current) return;
        try {
          if (jpeg && data instanceof Blob) {
            drawing = drawing.then(async () => {
              if (session !== current) return;
              const bitmap = await createImageBitmap(data);
              try {
                if (session !== current) return;
                if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
                  canvas.width = bitmap.width;
                  canvas.height = bitmap.height;
                }
                context.drawImage(bitmap, 0, 0);
                if (canvas.hidden) {
                  video.hidden = true;
                  canvas.hidden = false;
                  status.textContent = "";
                  // Recheck WebRTC on page reload in case the network path changed.
                  if (!wantsJpeg()) preferJpeg = true;
                }
                socket.send("frame");
                armTimeout(9000);
              } finally {
                bitmap.close();
              }
            });
            await drawing;
            return;
          }
          const reply = JSON.parse(data);
          if (reply.error) {
            // A reload may reach the server while the previous capture is closing.
            if (reply.error === "busy" && retryBusy) {
              reconnect(jpeg, 300, false);
              return;
            }
            fail(reply.error === "busy" ? "原生 UI 正在其他会话中使用" : "原生 UI 暂不可用");
            return;
          }
          if (jpeg) {
            if (reply.type !== "jpeg") throw Error("Unexpected stream response");
            canvas.toggleAttribute("data-interactive", reply.interactive === true);
          } else {
            await current.peer.setRemoteDescription(reply);
            if (session === current && video.currentTime === 0) armTimeout(1500);
          }
        } catch {
          failed("原生 UI 连接失败");
        }
      });
      socket.addEventListener("close", () => {
        failed("原生 UI 连接已断开");
      });
    } catch {
      failed("原生 UI 连接失败");
    }
  }

  function sync() {
    const replay = Boolean(window.CarrotVisionReplay?.isActive?.());
    const visible = isSelected() && window.CarrotVisionContentRuntime?.isActive()
      && !window.CarrotMiniHudMode?.isActive?.();
    select.hidden = replay;
    stage.classList.toggle("is-native-ui", Boolean(visible));
    panel.hidden = !visible;
    if (!visible || suspended || document.hidden || document.body.dataset.page !== "carrot") {
      if (session || reconnectTimer !== null) disconnect();
      needsRetry = false;
      return;
    }
    if (!session && reconnectTimer === null && !needsRetry) void connect();
  }

  function clickPicture(event) {
    const picture = event.currentTarget;
    if (!picture.hasAttribute("data-interactive")) return;
    const widthPixels = picture === video ? video.videoWidth : canvas.width;
    const heightPixels = picture === video ? video.videoHeight : canvas.height;
    if (!widthPixels || !heightPixels) return;
    const rect = picture.getBoundingClientRect();
    const scale = Math.min(rect.width / widthPixels, rect.height / heightPixels);
    const width = widthPixels * scale;
    const height = heightPixels * scale;
    const x = (event.clientX - rect.left - (rect.width - width) / 2) / width;
    const y = (event.clientY - rect.top - (rect.height - height) / 2) / height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    const point = JSON.stringify([x, y]);
    if (picture === video && session?.channel?.readyState === "open") session.channel.send(point);
    if (picture === canvas && session?.socket?.readyState === WebSocket.OPEN) session.socket.send(point);
  }
  video.addEventListener("click", clickPicture);
  canvas.addEventListener("click", clickPicture);

  const fullscreen = document.getElementById("carrotNativeFullscreen");
  if (fullscreen) {
    const updateFullscreen = () => {
      const active = Boolean(document.fullscreenElement || document.webkitFullscreenElement);
      fullscreen.textContent = active ? "退出全屏" : "全屏";
      fullscreen.setAttribute("aria-pressed", String(active));
    };
    fullscreen.addEventListener("click", () => { void window.ToggleCarrotFullscreen?.(); });
    document.addEventListener("fullscreenchange", updateFullscreen);
    document.addEventListener("webkitfullscreenchange", updateFullscreen);
    updateFullscreen();
  }

  select.addEventListener("change", () => {
    try { localStorage.setItem(preference, select.value); } catch {}
    if (isSelected()) {
      needsRetry = false;
      preferJpeg = false;
      if (session || reconnectTimer !== null) {
        status.textContent = "正在切换原生 UI 画面…";
        reconnect(wantsJpeg(), 50);
      }
    }
    window.syncCarrotRealtimeLifecycle(true);
  });
  retry.addEventListener("click", () => {
    preferJpeg = false;
    needsRetry = false;
    sync();
  });
  window.addEventListener("pagehide", () => { suspended = true; sync(); });
  window.addEventListener("pageshow", () => { suspended = false; sync(); });
  window.CarrotNativeUI = Object.freeze({ isSelected, sync });
})();
