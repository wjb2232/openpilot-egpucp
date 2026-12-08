"""Read the newest decision immediately before applying a longitudinal plan."""
import time

from openpilot.cereal import messaging
from openpilot.selfdrive.controls.lib.longitudinal_avoidance import AvoidanceExecutor

STALE_NS = round(AvoidanceExecutor.STALE_S * 1e9)
RECOVERY_WAIT_NS = 6_000_000


class AvoidanceInput:
  def __init__(self, service):
    self.service = service
    self.socket = messaging.sub_sock(service, conflate=True)
    self.message = None

  def _drain(self):
    message = messaging.recv_one_or_none(self.socket)
    if message is not None:
      self.message = message

  def read(self, previous_braking_stamp, can_wait):
    self._drain()
    start = time.monotonic_ns()
    previous_age = start - previous_braking_stamp
    waited_ns = 0
    if (can_wait and previous_braking_stamp
        and STALE_NS - RECOVERY_WAIT_NS <= previous_age <= STALE_NS + 3 * RECOVERY_WAIT_NS):
      deadline = start + RECOVERY_WAIT_NS
      while self.message is not None and self.message.valid:
        stamp = self.message.logMonoTime
        state = getattr(self.message, self.service)
        now = time.monotonic_ns()
        if state.activeTier >= 2 and 0 <= now - stamp <= STALE_NS:
          break
        remaining = deadline - now
        if remaining <= 0:
          break
        time.sleep(min(500_000, remaining) / 1e9)
        if time.monotonic_ns() >= deadline:
          break
        self._drain()
      waited_ns = time.monotonic_ns() - start
    now = time.monotonic_ns()
    stamp = self.message.logMonoTime if self.message is not None else 0
    good = self.message is not None and self.message.valid and 0 <= now - stamp <= STALE_NS
    targets = getattr(self.message, self.service).targets if good else ()
    return now, stamp, targets, good, waited_ns
