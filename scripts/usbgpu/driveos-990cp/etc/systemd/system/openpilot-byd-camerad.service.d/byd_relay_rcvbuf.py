#!/usr/bin/python3
"""Set only the validated DDS image sockets for this bridge build."""
import ctypes
import hashlib
import os
from pathlib import Path
import socket
import sys
import time

BIN = Path('/userdata/openpilot/scripts/usbgpu/byd_camera_direct')
SHA = '7c6f161f746c050fc45ab9a4e38ee16177a41b578b0c1885161c9d2c42574558'
TOPICS = {b'cameraFrontNarrow', b'cameraFrontWideLeft'}
BUFFER = 16 * 1024 * 1024
SO_RCVBUFFORCE = getattr(socket, 'SO_RCVBUFFORCE', 33)
assert os.uname().machine == 'aarch64'
assert hashlib.sha256(BIN.read_bytes()).hexdigest() == SHA, 'relay binary changed'
lib = ctypes.CDLL(None, use_errno=True)
lib.syscall.restype = ctypes.c_long

def sysfd(number, *args):
    fd = lib.syscall(number, *args)
    if fd < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return fd

def sockets(parent):
    found = {}
    try:
        import subprocess
        children = subprocess.run(['/usr/bin/pgrep', '-P', str(parent)], stdout=subprocess.PIPE, text=True).stdout.split()
        for pid in children:
            base = Path(f'/proc/{pid}')
            try:
                cmd = (base/'cmdline').read_bytes().split(b'\0')
                if len(cmd)<4 or cmd[1]!=b'relay' or cmd[2].rsplit(b'/',1)[-1] not in TOPICS:
                    continue
                if (base/'exe').resolve(strict=True) != BIN:
                    raise RuntimeError('relay executable mismatch')
                proc_fd = sysfd(434, int(pid), 0)  # arm64 pidfd_open
                try:
                    fd = sysfd(438, proc_fd, 8, 0)  # arm64 pidfd_getfd
                finally:
                    os.close(proc_fd)
                with socket.socket(fileno=fd) as s:
                    addr, port = s.getsockname()
                    if s.family != socket.AF_INET or s.type != socket.SOCK_DGRAM or addr!='0.0.0.0' or port<32768:
                        continue
                    sock = s.dup()
                topic = cmd[2].rsplit(b'/',1)[-1]
                if topic in found:
                    sock.close()
                    raise RuntimeError('duplicate relay')
                found[topic] = (pid, port, sock)
            except OSError:
                continue
        return found
    except BaseException:
        for _,_,s in found.values(): s.close()
        raise

def main():
    parent = int(sys.argv[1]); verify = '--verify' in sys.argv[2:]
    deadline = time.monotonic()+8
    while time.monotonic()<deadline:
        found = sockets(parent)
        try:
            if found.keys()==TOPICS:
                for name,(pid,port,s) in sorted(found.items()):
                    if not verify:
                        s.setsockopt(socket.SOL_SOCKET, SO_RCVBUFFORCE, BUFFER // 2)
                    got=s.getsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF)
                    if got!=BUFFER:
                        raise RuntimeError(f'{name!r} SO_RCVBUF expected {BUFFER}, got {got}')
                    print(f'relay {name.decode()} PID={pid} UDP={port} fd=8 SO_RCVBUF={got}',flush=True)
                return 0
        finally:
            for _,_,s in found.values(): s.close()
        time.sleep(.15)
    raise RuntimeError('validated relay sockets not ready')

if __name__=='__main__': sys.exit(main())
