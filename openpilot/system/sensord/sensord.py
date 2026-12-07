#!/usr/bin/env python3
import math
import os
import time
import ctypes
import fcntl
import select
import struct
import threading

import openpilot.cereal.messaging as messaging
from openpilot.cereal.services import SERVICE_LIST
from openpilot.common.utils import sudo_write
from openpilot.common.realtime import config_realtime_process, Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.common.gpio import gpiochip_get_ro_value_fd, gpioevent_data

try:
    import serial
except ImportError:
    serial = None

from openpilot.system.sensord.sensors.i2c_sensor import Sensor
from openpilot.system.sensord.sensors.lsm6ds3_accel import LSM6DS3_Accel
from openpilot.system.sensord.sensors.lsm6ds3_gyro import LSM6DS3_Gyro
from openpilot.system.sensord.sensors.lsm6ds3_temp import LSM6DS3_Temp

I2C_BUS_IMU = 1
FRAME_HDR = 0x55
JY62_ACCEL = 0x51
JY62_GYRO = 0x52
JY62_FRAME_LEN = 11


def uart_imu_configure(ser):
    for cmd in (
        bytes([0xFF, 0xAA, 0x69, 0x88, 0xB5]),
        bytes([0xFF, 0xAA, 0x02, 0x06, 0x00]),
        bytes([0xFF, 0xAA, 0x03, 0x09, 0x00]),
        bytes([0xFF, 0xAA, 0x00, 0x00, 0x00]),
    ):
        ser.write(cmd)
        time.sleep(0.05)


def uart_imu_loop(port, baud, stop):
    from openpilot.cereal import log as cereallog
    pm = messaging.PubMaster(["accelerometer", "gyroscope"])
    cloudlog.warning("sensord: UART IMU %s @ %d" % (port, baud))

    try:
        ser = serial.Serial(port, baud, timeout=0.2)
    except Exception as e:
        cloudlog.exception("sensord: serial open failed: %s" % e)
        return

    uart_imu_configure(ser)
    ser.reset_input_buffer()
    cloudlog.warning("sensord: UART IMU configured, parsing")

    buf = bytearray()
    frame_count = 0
    bad_hdr = 0
    bad_sum = 0

    while not stop.is_set():
        try:
            chunk = ser.read(512)
        except Exception:
            cloudlog.exception("sensord: serial err, reopen")
            try:
                ser.close()
            except Exception:
                pass
            time.sleep(1)
            try:
                ser = serial.Serial(port, baud, timeout=0.2)
                uart_imu_configure(ser)
                ser.reset_input_buffer()
            except Exception as e:
                cloudlog.exception("sensord: reopen failed: %s" % e)
            continue

        if not chunk:
            continue
        buf += chunk

        while len(buf) >= JY62_FRAME_LEN:
            if buf[0] != FRAME_HDR:
                buf.pop(0)
                bad_hdr += 1
                continue
            frame = bytes(buf[:JY62_FRAME_LEN])
            if sum(frame[:10]) & 0xFF != frame[10]:
                buf.pop(0)
                bad_sum += 1
                continue
            buf = buf[JY62_FRAME_LEN:]
            frame_count += 1
            typ = frame[1]
            ts = time.monotonic_ns()

            if typ == JY62_ACCEL:
                ax = int.from_bytes(frame[2:4], "little", signed=True) / 32768.0 * 16.0 * 9.81
                ay = int.from_bytes(frame[4:6], "little", signed=True) / 32768.0 * 16.0 * 9.81
                az = int.from_bytes(frame[6:8], "little", signed=True) / 32768.0 * 16.0 * 9.81
                msg = messaging.new_message("accelerometer", valid=True, logMonoTime=ts)
                msg.accelerometer.timestamp = ts
                msg.accelerometer.source = cereallog.SensorEventData.SensorSource.lsm6ds3
                a = msg.accelerometer.init("acceleration")
                # JY62 module is mounted with its raw Z axis pointing DOWN
                # (verified: static az ~= -9.73 m/s^2). Publish [az, ay, -ax] so
                # locationd's meas=[-v2,-v1,-v0]=[ax,-ay,-az] reads the comma
                # device frame (x-fwd, z-up: +9.81 at rest on meas[2]).
                a.v = [az, ay, -ax]
                pm.send("accelerometer", msg)
            elif typ == JY62_GYRO:
                wx = int.from_bytes(frame[2:4], "little", signed=True) / 32768.0 * 2000.0 * math.pi / 180.0
                wy = int.from_bytes(frame[4:6], "little", signed=True) / 32768.0 * 2000.0 * math.pi / 180.0
                wz = int.from_bytes(frame[6:8], "little", signed=True) / 32768.0 * 2000.0 * math.pi / 180.0
                msg = messaging.new_message("gyroscope", valid=True, logMonoTime=ts)
                msg.gyroscope.timestamp = ts
                msg.gyroscope.source = cereallog.SensorEventData.SensorSource.lsm6ds3
                g = msg.gyroscope.init("gyroUncalibrated")
                # Same frame as the accelerometer remap above: raw Z points DOWN,
                # so yaw (CCW-positive) = -wz lands on locationd's meas[2] = -v[0].
                g.v = [wz, wy, -wx]
                pm.send("gyroscope", msg)

            if frame_count % 500 == 0:
                cloudlog.info("sensord: UART IMU frames=%d bad_hdr=%d bad_sum=%d" % (frame_count, bad_hdr, bad_sum))

    try:
        ser.close()
    except Exception:
        pass
    cloudlog.warning("sensord: UART IMU stopped total_frames=%d" % frame_count)


IMU_EVDEV_SCALE_DIR = "/sys/class/input/imu330ba-accel"
EVDEV_EVENT = struct.Struct("<qqHHi")
EVIOCSCLOCKID = 0x400445A0
IMU_FRAME_CODES = (1, 2, 3, 4, 2, 3, 4, 2)
EVDEV_ACCEL_DEFAULT = 4000000.0
EVDEV_GYRO_DEFAULT = 64000.0


def _read_scale(name, default):
  try:
    with open(name) as f:
      return float(f.read().strip())
  except Exception:
    return default


def evdev_imu_loop(path, stop):
  from openpilot.cereal import log as cereallog
  pm = messaging.PubMaster(["accelerometer", "gyroscope"])
  accel_scale = _read_scale(IMU_EVDEV_SCALE_DIR + "/accel_scaling", EVDEV_ACCEL_DEFAULT)
  gyro_scale = _read_scale(IMU_EVDEV_SCALE_DIR + "/gyro_scaling", EVDEV_GYRO_DEFAULT)
  cloudlog.warning("sensord: evdev IMU %s accel_scale=%.0f gyro_scale=%.0f" % (path, accel_scale, gyro_scale))

  try:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
  except Exception as e:
    cloudlog.exception("sensord: evdev open failed: %s" % e)
    return

  phc_fd = None
  try:
    phc_fd = os.open("/dev/ptp0", os.O_RDONLY | os.O_CLOEXEC)
  except OSError:
    cloudlog.warning("sensord: /dev/ptp0 unavailable")
  try:
    fcntl.ioctl(fd, EVIOCSCLOCKID, struct.pack("i", time.CLOCK_MONOTONIC))
    monotonic_evdev = True
  except OSError:
    monotonic_evdev = False

  # The BYD driver sends two MSC_TIMESTAMP words (PHC nanoseconds), followed
  # by status, XYZ acceleration, XYZ angular velocity and sample sequence.
  values = []
  codes = []
  timestamp_words = []
  last_sample_ns = 0
  hardware_frames = 0
  frame_count = 0
  gyro_k = math.pi / 180.0 / gyro_scale
  g = 9.80665
  try:
    while not stop.is_set():
      try:
        data = os.read(fd, EVDEV_EVENT.size * 64)
      except BlockingIOError:
        time.sleep(0.001)
        continue
      except OSError:
        cloudlog.exception("sensord: evdev read err")
        break
      now = time.monotonic_ns()
      phc_offset = None
      if phc_fd is not None:
        try:
          phc_now = time.clock_gettime_ns((~phc_fd << 3) | 3)
          after = time.monotonic_ns()
          if after - now <= 100_000:
            phc_offset = (now + after) // 2 - phc_now
        except OSError:
          pass

      for sec, usec, kind, code, value in EVDEV_EVENT.iter_unpack(data):
        if (kind, code) == (0, 3):  # SYN_DROPPED
          values.clear()
          codes.clear()
          timestamp_words.clear()
          continue
        if kind != 4:
          continue
        if code == 5:
          if values or len(timestamp_words) == 2:
            values.clear()
            codes.clear()
            timestamp_words.clear()
          timestamp_words.append(value & 0xffffffff)
          continue
        if code == 1:
          values.clear()
          codes.clear()
        if len(values) == len(IMU_FRAME_CODES):
          continue
        codes.append(code)
        values.append(value)
        if len(values) != len(IMU_FRAME_CODES):
          continue
        stamp = timestamp_words[:]
        timestamp_words.clear()
        if tuple(codes) != IMU_FRAME_CODES:
          continue
        _, ax, ay, az, gx, gy, gz, _ = values
        values.clear()
        codes.clear()
        published = time.monotonic_ns()
        event_ns = sec * 1_000_000_000 + usec * 1000
        ts = event_ns if monotonic_evdev and 0 <= published - event_ns < 90_000_000 else published
        if phc_offset is not None and len(stamp) == 2:
          hardware_ns = ((stamp[0] << 32) | stamp[1]) + phc_offset
          if 0 <= published - hardware_ns < 90_000_000 and abs(hardware_ns - ts) < 20_000_000:
            ts = hardware_ns
            hardware_frames += 1
        if ts <= last_sample_ns:
          continue
        last_sample_ns = ts

        amsg = messaging.new_message("accelerometer", valid=True, logMonoTime=published)
        amsg.accelerometer.timestamp = ts
        amsg.accelerometer.source = cereallog.SensorEventData.SensorSource.lsm6ds3
        a = amsg.accelerometer.init("acceleration")
        # 器件 Z 轴朝下: 取反后静止时 z ~= +9.8 m/s^2
        a.v = [ax / accel_scale * g, ay / accel_scale * g, -az / accel_scale * g]
        pm.send("accelerometer", amsg)

        gmsg = messaging.new_message("gyroscope", valid=True, logMonoTime=published)
        gmsg.gyroscope.timestamp = ts
        gmsg.gyroscope.source = cereallog.SensorEventData.SensorSource.lsm6ds3
        gg = gmsg.gyroscope.init("gyroUncalibrated")
        gg.v = [gx * gyro_k, gy * gyro_k, -gz * gyro_k]
        pm.send("gyroscope", gmsg)

        frame_count += 1
        if frame_count % 500 == 0:
          cloudlog.info("sensord: evdev IMU frames=%d hardware_timestamps=%d" % (frame_count, hardware_frames))
  finally:
    if phc_fd is not None:
      os.close(phc_fd)
    os.close(fd)
  cloudlog.warning("sensord: evdev IMU stopped total_frames=%d" % frame_count)


def interrupt_loop(sensors, event):
    pm = messaging.PubMaster([s for _, s, i in sensors if i])
    fd = gpiochip_get_ro_value_fd("sensord", 0, 84)
    irq_path = "/proc/irq/336/smp_affinity_list"
    if not os.path.exists(irq_path):
        irq_path = "/proc/irq/335/smp_affinity_list"
    if os.path.exists(irq_path):
        sudo_write("1\n", irq_path)
    offset = time.time_ns() - time.monotonic_ns()
    poller = select.poll()
    poller.register(fd, select.POLLIN | select.POLLPRI)
    while not event.is_set():
        events = poller.poll(100)
        if not events:
            continue
        dat = os.read(fd, ctypes.sizeof(gpioevent_data) * 16)
        evd = gpioevent_data.from_buffer_copy(dat)
        cur_offset = time.time_ns() - time.monotonic_ns()
        if abs(cur_offset - offset) > 10 * 1e6:
            offset = cur_offset
            continue
        ts = evd.timestamp - cur_offset
        for sensor, service, intr in sensors:
            if intr:
                try:
                    evt = sensor.get_event(ts)
                    if not sensor.is_data_valid():
                        continue
                    msg = messaging.new_message(service, valid=True)
                    setattr(msg, service, evt)
                    pm.send(service, msg)
                except Sensor.DataNotReady:
                    pass
                except Exception:
                    cloudlog.exception("err %s" % service)


def polling_loop(sensor, service, event):
    pm = messaging.PubMaster([service])
    rk = Ratekeeper(SERVICE_LIST[service].frequency, print_delay_threshold=None)
    while not event.is_set():
        try:
            evt = sensor.get_event()
            if not sensor.is_data_valid():
                continue
            msg = messaging.new_message(service, valid=True)
            setattr(msg, service, evt)
            pm.send(service, msg)
        except Exception:
            cloudlog.exception("err %s" % service)
        rk.keep_time()


def main():
    config_realtime_process([1, ], 1)

    evdev_path = os.environ.get("IMU_EVDEV_PATH", "").strip()
    if evdev_path:
        stop = threading.Event()
        try:
            evdev_imu_loop(evdev_path, stop)
        except KeyboardInterrupt:
            stop.set()
        return

    uart_path = os.environ.get("IMU_UART_PATH", "").strip()
    if uart_path:
        if serial is None:
            cloudlog.exception("sensord: IMU_UART_PATH set but pyserial missing")
            return
        baud = int(os.environ.get("IMU_UART_BAUD", "115200"))
        stop = threading.Event()
        try:
            uart_imu_loop(uart_path, baud, stop)
        except KeyboardInterrupt:
            stop.set()
        return

    sensors_cfg = [
        (LSM6DS3_Accel(I2C_BUS_IMU), "accelerometer", True),
        (LSM6DS3_Gyro(I2C_BUS_IMU), "gyroscope", True),
        (LSM6DS3_Temp(I2C_BUS_IMU), "temperatureSensor", False),
    ]
    for sensor, _, _ in sensors_cfg:
        try:
            sensor.reset()
        except Exception:
            cloudlog.exception("init %s" % sensor)

    exit_event = threading.Event()
    threads = [threading.Thread(target=interrupt_loop, args=(sensors_cfg, exit_event), daemon=True)]
    for sensor, service, intr in sensors_cfg:
        try:
            sensor.init()
            if not intr:
                threads.append(threading.Thread(target=polling_loop, args=(sensor, service, exit_event), daemon=True))
        except Exception:
            cloudlog.exception("init %s" % service)

    try:
        for t in threads:
            t.start()
        while any(t.is_alive() for t in threads):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        exit_event.set()
        for t in threads:
            if t.is_alive():
                t.join()
        for sensor, _, _ in sensors_cfg:
            try:
                sensor.shutdown()
            except Exception:
                pass


if __name__ == "__main__":
    main()
