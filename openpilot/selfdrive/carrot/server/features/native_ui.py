"""On-demand capture of the openpilot X11 window."""
import asyncio
from fractions import Fraction
from ipaddress import ip_address
import json
import os
from pathlib import Path
import subprocess
from threading import Lock
import time

from aiohttp import WSMsgType, web


ACTIVE_VIEW = web.AppKey("native_ui_view", set)
CAN_FLAGS = tuple(Path(f"/sys/class/net/{name}/flags") for name in ("can0", "can1"))
VIDEO_TIME_BASE = Fraction(1, 90000)
JPEG_IN_FLIGHT = 2


def _xdotool(*args):
  return subprocess.check_output(["xdotool", *args], text=True, timeout=1).strip()


def _bench_input_enabled(remote):
  try:
    address = ip_address(remote or "")
    return address.is_private and not address.is_unspecified and all(
      not int(flags.read_text(), 16) & 1 for flags in CAN_FLAGS
    )
  except (OSError, ValueError):
    return False


def _click(window, remote, x, y):
  if not _bench_input_enabled(remote) or _xdotool("getwindowfocus") != window:
    return False
  geometry = dict(line.split("=", 1) for line in _xdotool("getwindowgeometry", "--shell", window).splitlines())
  px = min(int(geometry["WIDTH"]) - 1, int(x * int(geometry["WIDTH"])))
  py = min(int(geometry["HEIGHT"]) - 1, int(y * int(geometry["HEIGHT"])))
  _xdotool("mousemove", "--window", window, str(px), str(py), "mousedown", "1", "sleep", ".06", "mouseup", "1")
  return True


def _lan_offer_sdp(sdp):
  # The browser can start ICE checks against our UDP candidates. On isolated
  # LANs its privacy-protected mDNS names may be unresolvable from the domain
  # controller. Leave those ICE sections open for incoming peer-reflexive checks.
  lines = sdp.splitlines()
  candidates = {line for line in lines if line.startswith("a=candidate:") and len(fields := line.split()) > 4
                and fields[4].lower().endswith(".local")}
  if not candidates:
    return sdp
  return "\r\n".join(line for line in lines if line not in candidates and line != "a=end-of-candidates") + "\r\n"


def _capture_track(window, display):
  # Some Carrot Web targets do not ship X11 or the WebRTC dependencies.
  import av
  from aiortc import MediaStreamTrack
  from aiortc.mediastreams import MediaStreamError

  class NativeUITrack(MediaStreamTrack):
    kind = "video"

    def __init__(self):
      super().__init__()
      self.lock = Lock()
      self.capture = None
      self.first_time = None

    def read_frame(self, pixel_format="yuv420p"):
      with self.lock:
        if self.readyState != "live":
          raise EOFError
        if self.capture is None:
          # x11grab captures on demand. Keep the frame read during probing so
          # playback can start without waiting for another capture interval.
          self.capture = av.open(display, format="x11grab", timeout=(2, 2),
                                 options={"window_id": window, "framerate": "30", "probesize": "32",
                                          "analyzeduration": "1"})
          self.frames = self.capture.decode(video=0)
        frame = next(self.frames, None)
        if frame is None:
          raise EOFError
        if self.first_time is None:
          self.first_time = frame.time
        output = frame.reformat(format=pixel_format)
        output.pts = round((frame.time - self.first_time) / VIDEO_TIME_BASE)
        output.time_base = VIDEO_TIME_BASE
        return output

    async def recv(self):
      try:
        return await asyncio.to_thread(self.read_frame)
      except (av.FFmpegError, EOFError):
        self.stop()
        raise MediaStreamError from None

    def close_capture(self):
      with self.lock:
        if self.capture is not None:
          self.frames = None
          self.capture.close()
          self.capture = None

  return NativeUITrack()


async def _jpeg_stream(socket, track, allow_input, handle_input, pipelined):
  import av

  # Capture can overlap browser decoding while the credit limit bounds queued frames.
  limit = JPEG_IN_FLIGHT if pipelined else 1
  frame_slots = asyncio.BoundedSemaphore(limit)
  in_flight = 0
  encoder = None

  def encode():
    nonlocal encoder
    frame = track.read_frame(pixel_format="yuvj420p")
    if encoder is None:
      encoder = av.CodecContext.create("mjpeg", "w")
      encoder.width, encoder.height = frame.width, frame.height
      encoder.pix_fmt = "yuvj420p"
      encoder.time_base = VIDEO_TIME_BASE
      encoder.options = {"qscale": "5"}
    packet, = encoder.encode(frame)
    return bytes(packet)

  async def send_frames():
    nonlocal in_flight
    try:
      while not socket.closed:
        async with asyncio.timeout(8):
          await frame_slots.acquire()
        frame = await asyncio.to_thread(encode)
        in_flight += 1
        await socket.send_bytes(frame)
    except (av.FFmpegError, EOFError, OSError, TimeoutError):
      pass
    finally:
      await socket.close()

  await socket.send_json({"type": "jpeg", "interactive": allow_input})
  sender = asyncio.create_task(send_frames())
  try:
    async for message in socket:
      if message.type != WSMsgType.TEXT:
        continue
      if message.data == "frame":
        if in_flight:
          in_flight -= 1
          frame_slots.release()
      else:
        handle_input(message.data)
  finally:
    sender.cancel()
    await asyncio.gather(sender, return_exceptions=True)


async def native_ui(request):
  origin = request.headers.get("Origin")
  if origin != f"{request.scheme}://{request.host}" or request.headers.get("Sec-Fetch-Site") == "cross-site":
    raise web.HTTPForbidden(text="Same-origin requests only")

  socket = web.WebSocketResponse(heartbeat=8, max_msg_size=32 * 1024, compress=False)
  await socket.prepare(request)
  active = request.app[ACTIVE_VIEW]
  if active:
    await socket.send_json({"error": "busy"})
    await socket.close()
    return socket
  active.add(socket)

  track = None
  peer = None
  input_task = None
  try:
    display = os.environ.get("DISPLAY")
    if not display:
      raise OSError("No X11 display")
    window, = (await asyncio.to_thread(_xdotool, "search", "--onlyvisible", "--name", "^UI$")).split()
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCRtpSender, RTCSessionDescription

    message = await socket.receive(timeout=6)
    if message.type != WSMsgType.TEXT:
      return socket
    offer = json.loads(message.data)
    if not isinstance(offer, dict) or offer.get("type") not in ("offer", "jpeg"):
      raise ValueError("Invalid stream request")
    track = _capture_track(window, display)
    remote = request.remote
    allow_input = _bench_input_enabled(remote)
    last_click = 0.0

    def handle_input(raw, reply=None):
      nonlocal input_task, last_click
      now = time.monotonic()
      if (not allow_input or not isinstance(raw, str) or len(raw) > 80 or now - last_click < 0.18
          or (input_task is not None and not input_task.done()) or socket.closed):
        return
      try:
        x, y = json.loads(raw)
        if not all(type(value) in (int, float) and 0 <= value <= 1 for value in (x, y)):
          return
      except (TypeError, ValueError):
        return

      async def click():
        try:
          accepted = await asyncio.to_thread(_click, window, remote, x, y)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
          accepted = False
        if reply is not None:
          reply("clicked" if accepted else "blocked")

      last_click = now
      input_task = asyncio.create_task(click())

    if offer["type"] == "jpeg":
      await _jpeg_stream(socket, track, allow_input, handle_input, offer.get("pipelined") is True)
      return socket

    if not isinstance(offer.get("sdp"), str):
      raise ValueError("Invalid WebRTC offer")
    peer = RTCPeerConnection(RTCConfiguration(iceServers=[]))

    @track.on("ended")
    async def capture_ended():
      await socket.close()

    @peer.on("connectionstatechange")
    async def connection_changed():
      if peer.connectionState == "failed":
        await socket.close()

    @peer.on("datachannel")
    def data_channel(channel):
      if channel.label != "native-ui-input" or not allow_input:
        channel.close()
        return

      def reply(message):
        if channel.readyState == "open":
          channel.send(message)

      channel.on("message", lambda raw: handle_input(raw, reply))

    async with asyncio.timeout(6):
      await peer.setRemoteDescription(RTCSessionDescription(sdp=_lan_offer_sdp(offer["sdp"]), type="offer"))
      sender = peer.addTrack(track)
      transceiver = next(item for item in peer.getTransceivers() if item.sender == sender)
      transceiver.setCodecPreferences([codec for codec in RTCRtpSender.getCapabilities("video").codecs if codec.mimeType == "video/H264"])
      await peer.setLocalDescription(await peer.createAnswer())
    await socket.send_json({"sdp": peer.localDescription.sdp, "type": "answer", "interactive": allow_input})
    async for _ in socket:
      # All further traffic uses WebRTC. Keeping signaling open owns the peer's lifetime.
      pass
  except (OSError, ImportError, ValueError, subprocess.SubprocessError):
    if not socket.closed:
      try:
        await socket.send_json({"error": "unavailable"})
      except OSError:
        pass
  finally:
    try:
      if track is not None:
        track.stop()
      if peer is not None:
        await peer.close()
      if track is not None:
        await asyncio.to_thread(track.close_capture)
      if input_task is not None:
        await input_task
    finally:
      active.discard(socket)
      await socket.close()
  return socket


async def _shutdown(app):
  await asyncio.gather(*(socket.close() for socket in tuple(app[ACTIVE_VIEW])))


def register(app):
  app[ACTIVE_VIEW] = set()
  app.router.add_get("/stream/native-ui", native_ui)
  app.on_shutdown.append(_shutdown)
