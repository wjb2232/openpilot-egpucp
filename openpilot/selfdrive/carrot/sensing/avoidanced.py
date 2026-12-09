# 受管避让决策守护(P0 台架,P0=只出决策状态面,不碰控制链)
# 订阅 smallObjectTracks + carState → AvoidanceDecider(已签判据) → avoidanceState 20Hz
# 热重载: daemon 生死由 manager 按 AvoidanceEnabled 轮询门控(拨开关即起停,免重启);
# P2 影子: AvoidanceShadowEnabled 每周期热读 → /tmp/avoidance_shadow.json
# P3 影子: AvoidanceLateralEnabled 每周期热读 → 心跳 lateral 节(不接 EPS)
#   (线型/邻道 gap 无源 → L1 跨线恒拒,仅 L0 压线 S 可影子演练)
# P4 影子: SignalStopEnabled 每周期热读 → 心跳 signal 节
#   (灯色取自 tl_detd 台架通道 /tmp/tl_detd.json;停止线距离无源 →
#    aFloor 恒空,决策面状态照走,不碰控制链)
import argparse
import json
import sys
import time

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.selfdrive.carrot.sensing.avoidance_decider import AvoidanceDecider
from openpilot.selfdrive.carrot.sensing.avoidance_lateral import LateralAvoidance
from openpilot.selfdrive.carrot.sensing.avoidance_shadow import AvoidanceShadow
from openpilot.selfdrive.carrot.sensing.signal_decider import SignalStopDecider

HB_PATH = "/tmp/avoidanced.json"
TL_JSON = "/tmp/tl_detd.json"
MAX_INPUT_AGE_NS = 300_000_000


def read_tl_state():
  """tl_detd 台架通道: {"state": "red"/"yellow"/green*/null, "state_conf": x}。"""
  try:
    with open(TL_JSON) as f:
      d = json.load(f)
    state = d.get("state")
    conf = float(d.get("state_conf") or 0.0)
    if state is None:
      return None, 0.0
    return str(state), conf
  except Exception:
    return None, 0.0


def publish_state(pm, service, stamp, v_ego_kmh, max_tier, mono, targets):
  msg = messaging.new_message(service, valid=True, logMonoTime=stamp)
  st = getattr(msg, service)
  st.vEgoKmh = v_ego_kmh
  st.activeTier = max_tier
  st.monoProfile = mono
  lst = st.init("targets", len(targets))
  for j, r in enumerate(targets):
    lst[j].trackId = r["trackId"]
    lst[j].tier = r["tier"]
    lst[j].cls = r["cls"]
    lst[j].clsRaw = r["clsRaw"]
    lst[j].dM = r["dM"]
    lst[j].ttcS = -1.0 if r["ttcS"] is None else float(r["ttcS"])
    lst[j].tauPotS = -1.0 if r["tauPotS"] is None else float(r["tauPotS"])
    lst[j].vRel = r["vRel"]
    lst[j].hEstM = r["hEst"]
    lst[j].envelopeKmh = r["envelopeKmh"]
  pm.send(service, msg)


def inputs_fresh(now_ns, *messages):
  return all(m is not None and m.valid and 0 <= now_ns - m.logMonoTime <= MAX_INPUT_AGE_NS for m in messages)


def main(argv=None):
  ap = argparse.ArgumentParser()
  ap.add_argument("--mono", type=int, default=1, help="1=单目车型(45 档/3.2s,D1)")
  ap.add_argument("--hb-every", type=float, default=0.5)
  args, _ = ap.parse_known_args(argv if argv is not None else sys.argv[1:])

  dec = AvoidanceDecider(mono_profile=bool(args.mono))
  byd_dec = AvoidanceDecider(mono_profile=bool(args.mono), confirm_release=True)
  shadow = AvoidanceShadow(mono_profile=bool(args.mono))
  lateral = LateralAvoidance()
  signal = SignalStopDecider(enabled=False)
  params = Params()
  poller = messaging.Poller()
  for service in ("smallObjectTracks", "bydSmallObjectTracks"):
    messaging.sub_sock(service, poller=poller, conflate=True)
  cs_sock = messaging.sub_sock("carState", timeout=100, conflate=True)
  pm = messaging.PubMaster(["avoidanceState", "bydAvoidanceState"])
  hb_t = 0.0
  t0 = time.monotonic()
  last_t = t0
  km = 0.0
  n_pub = 0
  last = None
  csm = None
  print("avoidanced: mono=%d up" % args.mono)
  while True:
    received = {}
    for sock in poller.poll(100):
      message = messaging.recv_one_or_none(sock)
      if message is not None:
        received[message.which()] = message
    if not received:
      continue
    new_car_state = messaging.recv_one_or_none(cs_sock)
    if new_car_state is not None:
      csm = new_car_state
    now_ns = time.monotonic_ns()
    byd = received.get("bydSmallObjectTracks")
    if byd is not None:
      if inputs_fresh(now_ns, byd, csm):
        speed = csm.carState.vEgo * 3.6
        targets, tier, _ = byd_dec.decide(byd.bydSmallObjectTracks.tracks, speed, now_ns)
        publish_state(pm, "bydAvoidanceState", min(byd.logMonoTime, csm.logMonoTime), speed, tier, bool(args.mono), targets)
      else:
        pm.send("bydAvoidanceState", messaging.new_message("bydAvoidanceState", valid=False))
    ts = received.get("smallObjectTracks")
    if ts is None or not params.get_bool("AvoidanceEnabled"):
      continue
    if not inputs_fresh(now_ns, ts, csm):
      pm.send("avoidanceState", messaging.new_message("avoidanceState", valid=False))
      continue
    vEgo = csm.carState.vEgo * 3.6
    now = time.monotonic()
    km += (vEgo / 3.6) * max(0.0, min(0.5, now - last_t))
    last_t = now
    trs = ts.smallObjectTracks
    out, max_tier, tier_name = dec.decide(trs.tracks, vEgo, now_ns)
    # P2 影子(台架): 反事实计数,不碰控制链;开关每周期热读,默认 OFF
    shadow_on = params.get_bool("AvoidanceShadowEnabled")
    w_apply, w_floor, w_reason = shadow.update(
      out, vEgo / 3.6, 0.0, shadow_on, True, now, now_ns,
      genuine=True, dist_km=km, hb=True)
    # P3 影子(台架): 横向状态机,L0 压线可演练;L1 跨线因线型/gap 无源恒拒;offset 不接 EPS
    lat_on = params.get_bool("AvoidanceLateralEnabled")
    lead_m = params.get_int("AvoidanceLeadM")   # 修订29: 横向提前量热读(m),0=按剖面距离
    delta_m = params.get_float("AvoidanceDeltaM")  # 修订29: 避让幅度热读(m),0=按档位自动
    xy = {int(tr.trackId): (float(tr.x), float(tr.y)) for tr in trs.tracks}
    lat_targets = [{"x": xy.get(int(r["trackId"]), (999.0, 0.0))[0],
                    "y": xy.get(int(r["trackId"]), (999.0, 0.0))[1],
                    "cls": int(r["cls"]), "hEst": float(r["hEst"]),
                    "tier": int(r["tier"])} for r in out]
    lat = lateral.update(lat_targets, vEgo, now, lead_m=lead_m, delta_m=delta_m,
                         aeb_active=False, degraded=False) if lat_on else \
      {"level": 0, "phase": 0, "offsetCmd": 0.0, "aJointFloor": None,
       "reason": "disabled", "profile": None}
    # P4 影子(台架): 灯色 0.5s 节流;停止线无源 → d_stop=None(恒等安全)
    sig_on = params.get_bool("SignalStopEnabled")
    tl_t, tl_conf = read_tl_state()
    sig = signal.update(tl_t, tl_conf, None,
                        vEgo / 3.6, False, now) if sig_on else \
      {"state": "PROCEED", "reason": "disabled", "aFloor": None, "aim": None,
       "counters": signal.counters}
    publish_state(pm, "avoidanceState", min(ts.logMonoTime, csm.logMonoTime), vEgo, max_tier, bool(args.mono), out)
    n_pub += 1
    last = (len(out), max_tier, tier_name)
    if now - hb_t >= args.hb_every:
      hb_t = now
      try:
        with open(HB_PATH, "w") as f:
          json.dump({"t": time.time(), "pub": n_pub,
                      "hz_avg": round(n_pub / max(0.1, now - t0), 1),
                     "n": last[0] if last else 0, "activeTier": last[1] if last else 0,
                      "tier": last[2] if last else "-" , "vEgoKmh": round(vEgo, 1),
                      "shadowOn": shadow_on,
                      "shadow": {"km": round(shadow.km, 2), "ghost": shadow.n_ghost,
                                  "ghost1p5": shadow.n_ghost_1p5,
                                  "suff": shadow.n_suff, "insuff": shadow.n_insuff,
                                  "g2Pass": shadow.g2_pass()},
                      "latOn": lat_on, "sigOn": sig_on,
                      "lateral": {"level": lat["level"], "phase": lat["phase"],
                                    "offset": lat["offsetCmd"], "reason": lat["reason"],
                                    "leadM": lead_m, "deltaM": delta_m,
                                    "tgt": lat_targets[:2]},  # 修订29 诊断面: 横向输入快照
                      "signal": {"state": sig["state"], "reason": sig["reason"],
                                   "tl": tl_t, "counters": sig["counters"]}}, f)
      except Exception:
        pass


if __name__ == "__main__":
  main()
