#!/usr/bin/env python3
"""Expose read-only GNSS PPS clock anchors for the BYD DriveOS bench."""

import json
import os
from pathlib import Path
import struct
import time

SECOND = 1_000_000_000
PPS_REPORT = struct.Struct("<qq")
STATUS = Path("/run/byd-pps-sync/status.json")


def phase_ns(value):
    return (value + SECOND // 2) % SECOND - SECOND // 2


def write_status(report):
    temporary = STATUS.with_suffix(".tmp")
    temporary.write_text(json.dumps(report) + "\n")
    temporary.replace(STATUS)


def clock_pair(clock):
    before = time.monotonic_ns()
    value = time.clock_gettime_ns(clock)
    after = time.monotonic_ns()
    return (before + after) // 2, value, after - before


def capture(pps, phc):
    previous = None
    anchor = {}
    consecutive = 0
    last_status = 0
    while True:
        raw_before = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
        interval, offset = PPS_REPORT.unpack(os.read(pps, PPS_REPORT.size))
        raw_after = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
        now = time.monotonic_ns()
        if (interval, offset) != previous:
            previous = interval, offset
            if abs(interval - SECOND) <= 1_000_000 and offset > 0:
                mono, raw, uncertainty = clock_pair(time.CLOCK_MONOTONIC_RAW)
                # The OEM driver returns last pulse interval and UTC minus RAW.
                # Permit a pulse concurrent with read(), then reject stale intervals.
                utc = (raw_after + offset) // SECOND * SECOND
                pulse_mono = mono + utc - offset - raw
                old = anchor.get("pulseMonotonicNs")
                advance = pulse_mono - old if old is not None else 0
                consecutive = consecutive + 1 if abs(advance - SECOND) < 1_000_000 else 1
                phc_mono, phc_time, phc_uncertainty = clock_pair(phc)
                real_mono, realtime, _ = clock_pair(time.CLOCK_REALTIME)
                anchor = {
                    "pulseUtcNs": utc,
                    "pulseMonotonicNs": pulse_mono,
                    "periodRawNs": interval,
                    "phcMinusMonotonicNs": phc_time - phc_mono,
                    "phcPhaseNs": phase_ns(phc_time + pulse_mono - phc_mono),
                    "realtimeMinusUtcNs": realtime + pulse_mono - real_mono - utc,
                    "rawReadBracketNs": max(uncertainty, raw_after - raw_before),
                    "phcReadBracketNs": phc_uncertainty,
                }
            else:
                consecutive = 0
                anchor = {}
        age = now - anchor.get("pulseMonotonicNs", 0)
        if now - last_status >= SECOND // 4:
            locked = (consecutive >= 3 and 0 <= age < 1_500_000_000
                      and max(anchor["rawReadBracketNs"], anchor["phcReadBracketNs"]) < 100_000)
            write_status({**anchor, "locked": locked, "updatedMonotonicNs": now})
            last_status = now
        time.sleep(0.05)


def main():
    pps = os.open("/dev/GNSS_PPS", os.O_RDONLY | os.O_CLOEXEC)
    ptp = os.open("/dev/ptp0", os.O_RDONLY | os.O_CLOEXEC)
    try:
        capture(pps, (~ptp << 3) | 3)
    finally:
        os.close(ptp)
        os.close(pps)


if __name__ == "__main__":
    main()
