#!/usr/bin/env python3
import json
import os
import time
from collections import deque
from types import SimpleNamespace

from openpilot.cereal import car
from openpilot.common.params import Params
from openpilot.common.realtime import Priority, config_realtime_process
from openpilot.common.swaglog import cloudlog
from openpilot.common.runtime_diagnostics import RuntimeDiagnostics
from openpilot.selfdrive.controls.lib.ldw import LaneDepartureWarning
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.lib.longitudinal_avoidance import AvoidanceExecutor
from openpilot.selfdrive.controls.lib.avoidance_input import AvoidanceInput
from openpilot.selfdrive.controls.lib.longitudinal_fast_radar import (
  FastRadarOverlay,
  RadarStateOverride,
)
from openpilot.selfdrive.controls.lib.longitudinal_stopping_lead import StoppingLeadFilter
from openpilot.selfdrive.controls.lib.lateral_planner import LateralPlanner
import openpilot.cereal.messaging as messaging
from openpilot.selfdrive.carrot.carrot_functions import CarrotPlanner
from openpilot.selfdrive.carrot.sensing.byd_signal_planner import BydSignalPlanner
from openpilot.selfdrive.carrot.radar import effective_radar_track_mode
from openpilot.selfdrive.carrot.radar_motion.timing import front_radar_distance_delay_s


LIVE_TRACKS_FALLBACK_TIMEOUT_S = 0.10
MIN_LONGITUDINAL_PLAN_INTERVAL_NS = 25_000_000

# 修订28: S 型横向避让接真实控制。读 avoidanced 心跳 lateral 节的 offset 命令,
# 平滑后注入 lateral_planner 的 MPC 目标路径(path_xyz[:,1] += offset, 与 PathOffset 同机制),
# psis/curvatures/distances/position 全链一致, 车道线模式下转向控制器真实跟随绕行。
# 心跳 0.5s 节流: 新鲜门放宽到 2 个心跳周期; 超保持窗目标回 0, 沿 slew 限速退出。
AVOIDANCE_HB_PATH = "/tmp/avoidanced.json"
AVOIDANCE_LAT_FRESH_S = 1.0    # >2×心跳周期视为陈旧
AVOIDANCE_LAT_HOLD_S = 1.5     # 陈旧后保持最后命令的窗口,过窗沿 slew 回 0
AVOIDANCE_LAT_SLEW_MPS = 0.3   # 与 LateralAvoidance.OFFSET_RATE 一致,不放大限速


class AvoidanceLateralOverlay:
  """avoidanced 心跳 offsetCmd → MPC 目标路径横向平移量(车辆系,+y 向左)。
  状态机已按 0.3m/s slew, 此处在心跳节流台阶上二次平滑; 进程死/超窗同速率回 0。"""

  def __init__(self):
    self.value = 0.0
    self.last_cmd = 0.0
    self.last_cmd_t = -1e9
    self.last_call_t = 0.0

  def update(self, now: float) -> float:
    try:
      with open(AVOIDANCE_HB_PATH) as f:
        hb = json.load(f)
      if time.time() - float(hb.get("t", 0.0)) <= AVOIDANCE_LAT_FRESH_S:
        self.last_cmd = float((hb.get("lateral") or {}).get("offset", 0.0))
        self.last_cmd_t = now
    except (OSError, ValueError, TypeError):
      pass
    target = self.last_cmd if (now - self.last_cmd_t) <= AVOIDANCE_LAT_HOLD_S else 0.0
    dt = min(0.2, max(0.0, now - self.last_call_t)) if self.last_call_t else 0.0
    self.last_call_t = now
    step = AVOIDANCE_LAT_SLEW_MPS * dt
    if target > self.value:
      self.value = min(target, self.value + step)
    else:
      self.value = max(target, self.value - step)
    return self.value


def main():
  # Keep planning off camera/model cores and away from card's FIFO53 on core5.
  # Planner and radarcan share core4/FIFO51; controlsd/selfdrived use core6.
  config_realtime_process(4, Priority.CTRL_LOW)

  cloudlog.info("plannerd is waiting for CarParams")
  params = Params()
  CP = messaging.log_from_bytes(params.get("CarParams", block=True), car.CarParams)
  cloudlog.info("plannerd got CarParams: %s", CP.brand)

  # Keep Hyundai's existing radar-triggered fast path. Other brands can publish
  # radar at a different rate (VW MEB: 25 Hz), while the planner integrates at
  # DT_MDL = 50 ms. Preserve their original modelV2 clock independently of which
  # radar source supplies the lead observations.
  radar_track_mode = effective_radar_track_mode(
    CP.brand,
    CP.radarUnavailable,
    params.get_int("EnableRadarTracks"),
  )
  live_tracks_longitudinal = CP.brand == "hyundai" and radar_track_mode >= 1

  ldw = LaneDepartureWarning()
  longitudinal_planner = LongitudinalPlanner(CP)
  lateral_planner = LateralPlanner(CP, debug=False)
  fast_radar = FastRadarOverlay(
    front_radar_delay_s=front_radar_distance_delay_s(CP),
  )
  stopping_lead_filter = StoppingLeadFilter()

  pm = messaging.PubMaster(['longitudinalPlan', 'driverAssistance', 'lateralPlan'])
  # One process owns both planners to avoid another ~100 MB Python runtime.
  # Hyundai's two inputs wake this serial loop independently; no MPC overlaps.
  sm = messaging.SubMaster(
    ['carControl', 'carState', 'controlsState', 'liveParameters', 'radarState',
     'liveTracks', 'modelV2', 'selfdriveState', 'carrotMan', 'carrotNavi', 'livePose'],
    poll=(['modelV2', 'liveTracks'] if live_tracks_longitudinal else 'modelV2'),
    ignore_avg_freq=['radarState'],
  )
  carrot = CarrotPlanner()
  # The OEM source uses the same planner path with the existing execution interlock.
  # Keep OEM validation in shadow unless explicitly configured for control.
  byd_control = os.environ.get("BYD_MFR_AVOIDANCE_CONTROL") == "1"
  avoidance_input = AvoidanceInput("bydAvoidanceState" if byd_control else "avoidanceState")
  avoidance_exec = AvoidanceExecutor(mono_profile=True)
  avoidance_braking_stamp = 0
  byd_input = avoidance_input if byd_control else AvoidanceInput("bydAvoidanceState")
  byd_exec = avoidance_exec if byd_control else AvoidanceExecutor(mono_profile=True)
  byd_braking_stamp = 0
  byd_history = deque(maxlen=40)
  byd_signals = BydSignalPlanner()
  lat_avoid = AvoidanceLateralOverlay()                   # 修订28: 横向绕行 → MPC 目标注入
  model_frame = 0
  last_longitudinal_trigger_mono_ns = 0
  diagnostics = RuntimeDiagnostics('plannerd', cloudlog.event)

  while True:
    wait_start = time.monotonic()
    sm.update()
    loop_start, cpu_start = time.monotonic(), time.thread_time()
    timings = {'poll_ms': (loop_start - wait_start) * 1000}

    if sm.updated['radarState']:
      fast_radar.observe_radar_state(
        sm['radarState'],
        sm.logMonoTime['radarState'],
        sm.valid['radarState'] and sm.alive['radarState'],
      )

    # For a stably selected physical lead in normal radar ACC, liveTracks is
    # the longitudinal clock. Vision-only, experimental, Carrot blended, and
    # radarless/SCC-only operation retain the newest modelV2 clock.
    live_tracks_recent = (
      sm.seen['liveTracks']
      and time.monotonic() - sm.recv_time['liveTracks'] <= LIVE_TRACKS_FALLBACK_TIMEOUT_S
    )
    use_live_tracks_trigger = (
      live_tracks_longitudinal
      and not sm['selfdriveState'].experimentalMode
      and getattr(carrot, 'mode', 'acc') == 'acc'
      and live_tracks_recent
      and sm.valid['radarState']
      and sm.alive['radarState']
      and fast_radar.lead_one_ready(sm['radarState'])
    )
    planning_trigger = 'liveTracks' if use_live_tracks_trigger else 'modelV2'
    trigger_mono_ns = sm.logMonoTime[planning_trigger]
    trigger_interval_ok = (
      last_longitudinal_trigger_mono_ns == 0
      or trigger_mono_ns - last_longitudinal_trigger_mono_ns >= MIN_LONGITUDINAL_PLAN_INTERVAL_NS
    )
    run_longitudinal = sm.updated[planning_trigger] and trigger_interval_ok

    if run_longitudinal and sm.seen['modelV2']:
      # Bound unexpected replay/recovery bursts without filtering either
      # service's normal 20 Hz cadence.
      last_longitudinal_trigger_mono_ns = trigger_mono_ns
      planner_start = time.monotonic()

      if use_live_tracks_trigger:
        fast_radar_start = time.monotonic()
        fast_result = fast_radar.build(
          sm['radarState'],
          sm['liveTracks'],
          sm['carState'].vEgo,
          sm.logMonoTime['radarState'],
          sm.logMonoTime['liveTracks'],
          radar_state_valid=sm.valid['radarState'] and sm.alive['radarState'],
          live_tracks_valid=sm.valid['liveTracks'] and sm.alive['liveTracks'],
        )
        fast_radar_execution_time = time.monotonic() - fast_radar_start
        planner_sm = RadarStateOverride(sm, fast_result.radar_state)
      else:
        fast_result = None
        fast_radar_execution_time = 0.0
        planner_sm = sm

      # Apply after the fast overlay, which reconstructs vLead from vEgo+vRel.
      # Conditioning every ACC input path also covers model-clock fallbacks.
      stopping_radar_state = stopping_lead_filter.update(
        planner_sm['radarState'],
        stopping=(
          CP.openpilotLongitudinalControl
          and sm['controlsState'].longControlState == car.CarControl.Actuators.LongControlState.stopping
          and not sm['selfdriveState'].experimentalMode
          and getattr(carrot, 'mode', 'acc') == 'acc'
          and not sm['carState'].gasPressed
        ),
        v_ego=sm['carState'].vEgo,
        mono_time_ns=sm.logMonoTime['liveTracks' if fast_result is not None and fast_result.lead_mask else 'radarState'],
        valid=(
          sm.valid['radarState'] and sm.alive['radarState']
          and sm.valid['carState'] and sm.alive['carState']
          and (not use_live_tracks_trigger or (sm.valid['liveTracks'] and sm.alive['liveTracks']))
        ),
      )
      planner_sm = RadarStateOverride(planner_sm, stopping_radar_state)

      longitudinal_planner.update(planner_sm, carrot)
      car_state = sm['carState']
      longitudinal_active = (
        CP.openpilotLongitudinalControl and sm.all_checks(service_list=['carControl', 'carState', 'selfdriveState'])
        and sm['carControl'].longActive and sm['selfdriveState'].enabled
      )
      avoidance_enabled = CP.openpilotLongitudinalControl and params.get_bool("AvoidanceExecEnabled")
      moving = car_state.vEgo > CP.vEgoStopping and not (car_state.brakePressed or car_state.gasPressed)
      base_acceleration = longitudinal_planner.output_a_target
      if not byd_control:
        candidate_plan = SimpleNamespace(output_a_target=base_acceleration,
                                         output_v_target_now=longitudinal_planner.output_v_target_now,
                                         output_should_stop=longitudinal_planner.output_should_stop,
                                         coasting_target=longitudinal_planner.coasting_target)
      now_ns, stamp, targets, valid, waited_ns = avoidance_input.read(
        avoidance_braking_stamp, longitudinal_active and avoidance_enabled and moving)
      avoidance_exec.apply_to_plan(
        longitudinal_planner, targets, car_state, CP.vEgoStopping, now_ns / 1e9, stamp,
        enabled=avoidance_enabled, engaged=longitudinal_active, hb=valid,
      )
      avoidance_braking_stamp = stamp if avoidance_exec.last['floor'] is not None else 0
      if byd_control:
        candidate_plan = longitudinal_planner
      else:
        # A private plan uses the same executor to produce comparable road logs.
        now_ns, stamp, targets, valid, waited_ns = byd_input.read(byd_braking_stamp, False)
        if valid or byd_braking_stamp or byd_exec.holding_stop:
          byd_exec.apply_to_plan(candidate_plan, targets, car_state, CP.vEgoStopping, now_ns / 1e9, stamp,
                                 enabled=CP.openpilotLongitudinalControl,
                                 engaged=sm.valid['carState'] and sm.alive['carState'], hb=False)
        else:
          # No OEM publisher on other platforms.
          byd_exec.last = {"floor": None, "reason": "no_input"}
      candidate_braking = byd_exec.last['floor'] is not None
      if valid or byd_braking_stamp:
        byd_history.append({
          "ns": now_ns, "input_ns": stamp, "frame": int(sm['modelV2'].frameId),
          "base_a": float(base_acceleration), "candidate_a": float(candidate_plan.output_a_target),
          "actual_a": float(longitudinal_planner.output_a_target), "v_ego": float(car_state.vEgo),
          "long_active": longitudinal_active, "brake": bool(car_state.brakePressed), "gas": bool(car_state.gasPressed),
          "targets": [(int(t.trackId), int(t.tier), float(t.dM)) for t in list(targets)[:8]],
        })
      if byd_braking_stamp and not candidate_braking and moving:
        cloudlog.event("byd_avoidance_interrupted", monotonic_ns=now_ns, previous_ns=byd_braking_stamp,
                       input_ns=stamp, input_valid=valid, reason=byd_exec.last['reason'], wait_ns=waited_ns,
                       model_frame=int(sm['modelV2'].frameId), base_a=float(base_acceleration),
                       candidate_a=float(candidate_plan.output_a_target), actual_a=float(longitudinal_planner.output_a_target),
                       v_ego=float(car_state.vEgo), long_active=longitudinal_active, shadow=not byd_control,
                       recent_plans=list(byd_history))
      byd_braking_stamp = stamp if candidate_braking else 0
      byd_signal = byd_signals.update(loop_start)
      if byd_signal is not None:
        cloudlog.event("byd_signal_planner", **byd_signal, model_frame=int(sm['modelV2'].frameId),
                       actual_a=float(longitudinal_planner.output_a_target), long_active=longitudinal_active)
      planner_execution_time = time.monotonic() - planner_start
      longitudinal_planner.publish(
        planner_sm,
        pm,
        carrot,
        planner_execution_time=planner_execution_time,
        live_tracks_mono_time=(sm.logMonoTime['liveTracks'] if sm.seen['liveTracks'] else 0),
        fast_lead_mask=(fast_result.lead_mask if fast_result is not None else 0),
        fast_lead_track_id=(fast_result.lead_one_track_id if fast_result is not None else -1),
        planning_trigger=planning_trigger,
        fast_radar_execution_time=fast_radar_execution_time,
        fast_lead_reason=(fast_result.lead_one_reason if fast_result is not None else 'inactive'),
      )
      timings['longitudinal_ms'] = (time.monotonic() - planner_start) * 1000

    if sm.updated['modelV2']:
      lateral_start = time.monotonic()
      timings['model_age_at_lateral_ms'] = (lateral_start - sm.logMonoTime['modelV2'] * 1e-9) * 1000
      model_frame += 1
      lat_offset = lat_avoid.update(lateral_start)   # 修订28: S 型绕行平移量
      lateral_planner.update(sm, carrot, lat_offset=lat_offset)
      lateral_planner.publish(sm, pm, carrot)

      ldw.update(model_frame, sm['modelV2'], sm['carState'], sm['carControl'])
      msg = messaging.new_message('driverAssistance')
      msg.valid = sm.all_checks(['carState', 'carControl', 'modelV2', 'liveParameters'])
      msg.driverAssistance.leftLaneDeparture = ldw.left
      msg.driverAssistance.rightLaneDeparture = ldw.right
      pm.send('driverAssistance', msg)
      timings['lateral_and_assistance_ms'] = (time.monotonic() - lateral_start) * 1000

    diagnostics.record(
      context={'planning_trigger': planning_trigger, 'model_frame_id': int(sm['modelV2'].frameId)},
      work_ms=(time.monotonic() - loop_start) * 1000, thread_cpu_ms=(time.thread_time() - cpu_start) * 1000,
      model_updated=int(sm.updated['modelV2']), longitudinal_run=int(run_longitudinal and sm.seen['modelV2']), **timings,
    )


if __name__ == "__main__":
  main()
