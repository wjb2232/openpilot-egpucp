#!/usr/bin/env python3
"""TRT ONNX inference backend for modeld.

Loads a serialized TensorRT plan (built from the ONNX model) and runs it as a
drop-in replacement for the tinygrad model runner. The caller keeps tinygrad's
warp/queue logic; only the final ONNX execution is delegated here.

CUDA context isolation: tinygrad creates its own CUDA context; TRT must run in
its own context to avoid clobbering tinygrad's current-context state. We create
a dedicated context on init and push/pop it around every execute + memcpy.
"""
import ctypes
import glob
import numpy as np
import tensorrt as trt


def _load_library(patterns: list[str]) -> ctypes.CDLL:
  """按 ldconfig 名称或 glob 路径加载第一个可用的库, 兼容不同 CUDA 版本/安装位置。"""
  for pattern in patterns:
    for path in sorted(glob.glob(pattern), reverse=True) or [pattern]:
      try:
        return ctypes.CDLL(path)
      except OSError:
        continue
  raise OSError(f"cannot load any of {patterns}")


class TrtRunner:
  def __init__(self, plan_path: str, feedback_pairs: dict[str, str] | None = None,
               d2h_outputs: list[str] | None = None):
    """feedback_pairs: 状态回环映射 {输入名: 输出名}。每帧 execute 前把上帧
    输出缓冲 D2D 拷回输入缓冲, 输入不再走 H2D、输出不再 D2H —— 数据本来就在
    显存里, 每帧两趟 8.4MB 的 memcpy 是纯浪费。
    d2h_outputs: 需要拷回宿主的输出名列表; None = 全部拷回(旧行为)。"""
    self.plan_path = plan_path
    self.feedback_pairs = dict(feedback_pairs or {})
    self._d2h_outputs = d2h_outputs  # IO 布局建立后再解析(None = 全部)

    # cudart + cuda driver API
    self.cudart = _load_library(['libcudart.so', 'libcudart.so.11.*', 'libcudart.so.12.*',
                                 '/usr/local/cuda/lib64/libcudart.so*',
                                 '/usr/local/cuda-*/lib64/libcudart.so*'])
    self.cudart.cudaMalloc.restype = ctypes.c_int
    self.cudart.cudaFree.restype = ctypes.c_int
    self.cudart.cudaMemcpy.restype = ctypes.c_int
    self.cudart.cudaDeviceSynchronize.restype = ctypes.c_int
    # CRITICAL: without argtypes, ctypes converts Python int args to 32-bit
    # c_int — a host pointer like 0xffff9ade04d20 truncates to 0xade04d20 and
    # memcpy SIGSEGVs in cudaMemcpy during warmup. Declare all signatures.
    self.cudart.cudaMalloc.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t]
    self.cudart.cudaFree.argtypes = [ctypes.c_void_p]
    self.cudart.cudaMemcpy.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    self.cudart.cudaMemset.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t]
    self.cudart.cudaMemset.restype = ctypes.c_int
    self.cudart.cudaDeviceSynchronize.argtypes = []
    # CUDA Graph 路径 (CUDA 11.4 runtime API 签名)
    self.cudart.cudaStreamCreateWithFlags.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint]
    self.cudart.cudaStreamCreateWithFlags.restype = ctypes.c_int
    self.cudart.cudaStreamDestroy.argtypes = [ctypes.c_void_p]
    self.cudart.cudaStreamSynchronize.argtypes = [ctypes.c_void_p]
    self.cudart.cudaStreamSynchronize.restype = ctypes.c_int
    self.cudart.cudaMemcpyAsync.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_void_p]
    self.cudart.cudaMemcpyAsync.restype = ctypes.c_int
    self.cudart.cudaHostAlloc.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t, ctypes.c_uint]
    self.cudart.cudaHostAlloc.restype = ctypes.c_int
    self.cudart.cudaFreeHost.argtypes = [ctypes.c_void_p]
    self.cudart.cudaFreeHost.restype = ctypes.c_int
    self.cudart.cudaStreamBeginCapture.argtypes = [ctypes.c_void_p, ctypes.c_int]
    self.cudart.cudaStreamBeginCapture.restype = ctypes.c_int
    self.cudart.cudaStreamEndCapture.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    self.cudart.cudaStreamEndCapture.restype = ctypes.c_int
    self.cudart.cudaGraphInstantiate.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
    self.cudart.cudaGraphInstantiate.restype = ctypes.c_int
    self.cudart.cudaGraphLaunch.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    self.cudart.cudaGraphLaunch.restype = ctypes.c_int
    self.cudart.cudaGraphExecDestroy.argtypes = [ctypes.c_void_p]
    self.cudart.cudaGraphExecDestroy.restype = ctypes.c_int
    self.cudart.cudaGraphDestroy.argtypes = [ctypes.c_void_p]
    self.cudart.cudaGraphDestroy.restype = ctypes.c_int
    self.drv = _load_library(['libcuda.so.1', 'libcuda.so',
                              '/usr/lib/libcuda.so*', '/usr/lib/aarch64-linux-gnu/libcuda.so*'])
    self.drv.cuInit.restype = ctypes.c_int
    self.drv.cuCtxCreate_v2.restype = ctypes.c_int
    self.drv.cuCtxPushCurrent_v2.restype = ctypes.c_int
    self.drv.cuCtxPopCurrent_v2.restype = ctypes.c_int
    self.drv.cuCtxCreate_v2.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int]
    self.drv.cuCtxPushCurrent_v2.argtypes = [ctypes.c_void_p]

    # 自建 context(隔离 tinygrad)。
    # NOTE: 不能用 assert 检查返回码!manager 以 PYTHONOPTIMIZE=1 运行,
    # assert 全被剥离后 CUDA 错误被静默吞掉(dev=None, 输出全 0, 无轨迹)。
    # 显式检查 + 抛异常,任何模式都生效。
    def cuda_check(rc: int, what: str) -> None:
      if rc != 0:
        raise RuntimeError(f"CUDA {what} failed rc={rc}")

    cuda_check(self.drv.cuInit(0), "cuInit")
    self.cu_ctx = ctypes.c_void_p()
    cuda_check(self.drv.cuCtxCreate_v2(ctypes.byref(self.cu_ctx), 0, 0), "cuCtxCreate_v2")
    if not self.cu_ctx.value:
      raise RuntimeError("cuCtxCreate_v2 returned NULL context")
    cuda_check(self.drv.cuCtxPushCurrent_v2(self.cu_ctx), "cuCtxPushCurrent_v2")

    # 在自建 context 建立之后再反序列化: TRT 8.6 的 cuTENSOR handle 绑定当前 context,
    # 若先反序列化(此时用 primary context)再切到自建 context, 执行会报
    # "invalid resource handle"。
    logger = trt.Logger(trt.Logger.WARNING)
    runtime = trt.Runtime(logger)
    with open(plan_path, 'rb') as f:
      self.engine = runtime.deserialize_cuda_engine(f.read())
    self.ctx = self.engine.create_execution_context()

    # IO layout
    dtype_map = {trt.DataType.FLOAT: np.float32, trt.DataType.HALF: np.float16, trt.DataType.UINT8: np.uint8}
    self.io = {}
    self.input_names = []
    self.output_names = []
    names = [self.engine.get_tensor_name(i) for i in range(self.engine.num_io_tensors)]
    for n in names:
      shape = self.engine.get_tensor_shape(n)
      dt = self.engine.get_tensor_dtype(n)
      npdt = dtype_map[dt]
      nbytes = int(np.prod(shape)) * np.dtype(npdt).itemsize
      dev = self._cuda_malloc(nbytes)
      self.io[n] = dict(shape=tuple(shape), dt=dt, npdt=npdt, nbytes=nbytes, dev=dev)
      if self.engine.get_tensor_mode(n) == trt.TensorIOMode.INPUT:
        self.input_names.append(n)
      else:
        self.output_names.append(n)
    self.bindings = [self.io[n]['dev'] for n in names]
    self.d2h_outputs = set(self.output_names) if self._d2h_outputs is None else set(self._d2h_outputs)
    # skip_h2d: 调用方(如 GPU warp)直接写设备缓冲的输入, run_np 不再上传覆盖
    self.skip_h2d: set[str] = set()
    # stateful 契约(N16 等)是 1 个 outputs + 5 个 next_state_* 输出;全部拷回。
    self.out_hosts = {n: np.zeros(int(np.prod(self.io[n]['shape'])), dtype=self.io[n]['npdt'])
                      for n in self.output_names}

    # ---- CUDA Graph 路径 ----
    # N16 引擎 5 个内部辅助流的每层 launch/event 开销占 GPU time 大头(kernel
    # 纯计算 ~3.15ms, execute 端到端 ~26ms)。整图捕获后每帧只剩 1 次
    # cudaGraphLaunch。捕获要求绑定地址恒定: n16 输入 shape 全静态、io 设备
    # 缓冲 __init__ 固定分配、feedback/skip 输入每帧直写同一 device 缓冲。
    self._stream = ctypes.c_void_p()
    rc = self.cudart.cudaStreamCreateWithFlags(ctypes.byref(self._stream), 0x01)  # NonBlocking
    cuda_check(rc, "cudaStreamCreateWithFlags")
    self._pinned_in: dict[str, dict] = {}
    self._pinned_out: dict[str, dict] = {}
    self._graph_exec: int | None = None
    self._warmup = 0
    self._graph_failed = False
    try:
      # pinned staging: 捕获图内的 cudaMemcpyAsync host 端必须 pinned, 否则
      # 驱动隐式同步破坏捕获。in 缓冲每帧在捕获外由同步 cudaMemcpy 填充。
      for n in self.input_names:
        if n not in self.feedback_pairs:
          self._pinned_in[n] = self._pinned_buffer(self.io[n]['nbytes'], self.io[n]['npdt'])
      for n in self.d2h_outputs:
        self._pinned_out[n] = self._pinned_buffer(self.io[n]['nbytes'], self.io[n]['npdt'])
    except Exception:
      self._free_graph_resources()
      self._graph_failed = True

  def _push(self):
    rc = self.drv.cuCtxPushCurrent_v2(self.cu_ctx)
    if rc != 0:
      raise RuntimeError(f"cuCtxPushCurrent_v2 rc={rc}")

  def _pop(self):
    ctx = ctypes.c_void_p()
    rc = self.drv.cuCtxPopCurrent_v2(ctypes.byref(ctx))
    if rc != 0:
      raise RuntimeError(f"cuCtxPopCurrent_v2 rc={rc}")

  def _cuda_malloc(self, nbytes: int) -> int:
    ptr = ctypes.c_void_p()
    rc = self.cudart.cudaMalloc(ctypes.byref(ptr), nbytes)
    if rc != 0 or not ptr.value:
      raise RuntimeError(f"cudaMalloc rc={rc} size={nbytes}")
    return ptr.value

  def _pinned_buffer(self, nbytes: int, npdt) -> dict:
    ptr = ctypes.c_void_p()
    rc = self.cudart.cudaHostAlloc(ctypes.byref(ptr), nbytes, 0)  # cudaHostAllocDefault
    if rc != 0 or not ptr.value:
      raise RuntimeError(f"cudaHostAlloc rc={rc} size={nbytes}")
    ct = {np.float32: ctypes.c_float, np.float16: ctypes.c_uint16, np.uint8: ctypes.c_ubyte}[npdt]
    buf = (ct * (nbytes // np.dtype(npdt).itemsize)).from_address(ptr.value)
    host = np.frombuffer(buf, dtype=npdt)
    host.flags.writeable = True
    return dict(ptr=ptr.value, host=host)

  def _enqueue_ops(self) -> None:
    """捕获图内容(须在 cudaStreamBeginCapture 之后调用): feedback D2D +
    staging H2D + TRT enqueue + 输出 D2H, 全部异步到专用 stream。capture
    只记录不执行, staging 内容此刻未初始化没有影响。"""
    for dst, src in self.feedback_pairs.items():
      rc = self.cudart.cudaMemcpyAsync(ctypes.c_void_p(self.io[dst]['dev']),
                                       ctypes.c_void_p(self.io[src]['dev']),
                                       self.io[dst]['nbytes'], 3, self._stream)  # D2D
      if rc != 0:
        raise RuntimeError(f"graph D2D {dst}<-{src} rc={rc}")
    for n in self.input_names:
      if n in self.feedback_pairs or n in self.skip_h2d:
        continue
      rc = self.cudart.cudaMemcpyAsync(ctypes.c_void_p(self.io[n]['dev']),
                                       ctypes.c_void_p(self._pinned_in[n]['ptr']),
                                       self.io[n]['nbytes'], 1, self._stream)  # H2D
      if rc != 0:
        raise RuntimeError(f"graph H2D {n} rc={rc}")
    # execute_v2 是同步接口不能被捕获; execute_async_v2(异步) + 固定 bindings
    # 支持 stream capture(TRT 内部辅助流会经 event 关联进捕获图)。
    # NOTE: Python API 是 execute_async_v2, 不是 C++ 的 enqueue_v2。
    if not self.ctx.execute_async_v2(self.bindings, self._stream.value):
      raise RuntimeError("TRT execute_async_v2 returned False during capture")
    for n in self.d2h_outputs:
      rc = self.cudart.cudaMemcpyAsync(ctypes.c_void_p(self._pinned_out[n]['ptr']),
                                       ctypes.c_void_p(self.io[n]['dev']),
                                       self.io[n]['nbytes'], 2, self._stream)  # D2H
      if rc != 0:
        raise RuntimeError(f"graph D2H {n} rc={rc}")

  def _capture_graph(self) -> None:
    graph = ctypes.c_void_p()
    rc = self.cudart.cudaStreamBeginCapture(self._stream, 1)  # ThreadLocal
    if rc != 0:
      raise RuntimeError(f"cudaStreamBeginCapture rc={rc}")
    err = None
    try:
      self._enqueue_ops()
    except Exception as exc:
      err = exc  # EndCapture 必须执行, 否则流永久停留在 capture 状态
    rc_end = self.cudart.cudaStreamEndCapture(self._stream, ctypes.byref(graph))
    if err is not None:
      raise err
    if rc_end != 0 or not graph.value:
      raise RuntimeError(f"cudaStreamEndCapture rc={rc_end} graph=0x{graph.value or 0:x}")
    gexec = ctypes.c_void_p()
    # CUDA 11.x 签名: (pGraphExec, graph, pErrorNode, pLogBuffer, bufferSize)
    rc = self.cudart.cudaGraphInstantiate(ctypes.byref(gexec), graph, None, None, 0)
    self.cudart.cudaGraphDestroy(graph)
    if rc != 0 or not gexec.value:
      raise RuntimeError(f"cudaGraphInstantiate rc={rc}")
    self._graph_exec = gexec.value

  def _run_eager(self, inputs: dict[str, np.ndarray]) -> np.ndarray:
    # 状态回loop: 上帧 next_* 输出仍在显存, D2D 直接回填本帧输入缓冲。
    for dst, src in self.feedback_pairs.items():
      rc = self.cudart.cudaMemcpy(ctypes.c_void_p(self.io[dst]['dev']),
                                  ctypes.c_void_p(self.io[src]['dev']),
                                  self.io[dst]['nbytes'], 3)  # D2D
      if rc != 0:
        raise RuntimeError(f"cudaMemcpy D2D {dst}<-{src} rc={rc}")
    for n in self.input_names:
      if n in self.feedback_pairs or n in self.skip_h2d:
        continue
      arr = inputs[n]
      if arr.dtype != self.io[n]['npdt']:
        raise TypeError(f'{n}: want {self.io[n]["npdt"]}, got {arr.dtype}')
      arr = np.ascontiguousarray(arr).ravel()
      rc = self.cudart.cudaMemcpy(ctypes.c_void_p(self.io[n]['dev']),
                                  arr.ctypes.data, arr.nbytes, 1)  # H2D
      if rc != 0:
        raise RuntimeError(f"cudaMemcpy H2D {n} rc={rc}")
    if not self.ctx.execute_v2(self.bindings):
      raise RuntimeError("TRT execute_v2 returned False")
    for n in self.output_names:
      if n not in self.d2h_outputs:
        continue
      rc = self.cudart.cudaMemcpy(self.out_hosts[n].ctypes.data,
                                  ctypes.c_void_p(self.io[n]['dev']),
                                  self.out_hosts[n].nbytes, 2)  # D2H
      if rc != 0:
        raise RuntimeError(f"cudaMemcpy D2H {n} rc={rc}")
    if len(self.output_names) == 1:
      return self.out_hosts[self.output_names[0]].copy()
    # 多输出: 返回宿主缓冲视图。缓冲在下次 run_np 前保持有效, 调用方必须
    # 在下一帧之前完成解析/回填(modeld 的单线程帧循环保证这一点)。
    return {n: self.out_hosts[n] for n in self.output_names if n in self.d2h_outputs}

  def _run_graph(self, inputs: dict[str, np.ndarray]) -> np.ndarray:
    # 1) 帧输入 → pinned staging (同步 memcpy, 在捕获外、graphLaunch 之前)
    for n in self.input_names:
      if n in self.feedback_pairs or n in self.skip_h2d:
        continue
      arr = inputs[n]
      if arr.dtype != self.io[n]['npdt']:
        raise TypeError(f'{n}: want {self.io[n]["npdt"]}, got {arr.dtype}')
      arr = np.ascontiguousarray(arr).ravel()
      rc = self.cudart.cudaMemcpy(ctypes.c_void_p(self._pinned_in[n]['ptr']),
                                  arr.ctypes.data, arr.nbytes, 1)  # H2D
      if rc != 0:
        raise RuntimeError(f"pinned H2D {n} rc={rc}")
    # 2) 整帧推理 = 1 次 graphLaunch(图内依捕获序: D2D/H2D/enqueue/D2H)
    rc = self.cudart.cudaGraphLaunch(ctypes.c_void_p(self._graph_exec), self._stream)
    if rc != 0:
      raise RuntimeError(f"cudaGraphLaunch rc={rc}")
    rc = self.cudart.cudaStreamSynchronize(self._stream)
    if rc != 0:
      raise RuntimeError(f"cudaStreamSynchronize rc={rc}")
    # 3) 结果 = pinned 缓冲视图(下一帧 launch 前有效, 契约同 eager 多输出路径)
    outs = {n: self._pinned_out[n]['host'] for n in self.output_names if n in self.d2h_outputs}
    if len(self.output_names) == 1:
      return outs[self.output_names[0]].copy()
    return outs

  def run_np(self, inputs: dict[str, np.ndarray]) -> np.ndarray:
    self._push()
    try:
      if self._graph_exec is not None:
        return self._run_graph(inputs)
      ret = self._run_eager(inputs)
      # 前 3 帧 eager: TRT 首次 enqueue 有一次性初始化(内部内存池/JIT),
      # 必须在捕获前完成, 否则捕获图会固化或错过非捕获操作。
      if not self._graph_failed:
        self._warmup += 1
        if self._warmup >= 3:
          try:
            self._capture_graph()
            print('TrtRunner: CUDA Graph captured, per-frame single-launch path active')
          except Exception as exc:
            self._graph_failed = True
            print(f'TrtRunner: CUDA Graph capture failed, staying eager: {exc}')
      return ret
    finally:
      self._pop()

  def zero_device_feedback(self) -> None:
    """清零回环两端(输入+输出)的设备缓冲, 配合 reset() 使用。"""
    if not self.feedback_pairs:
      return
    self._push()
    try:
      for dst, src in self.feedback_pairs.items():
        for n in (dst, src):
          rc = self.cudart.cudaMemset(ctypes.c_void_p(self.io[n]['dev']), 0, self.io[n]['nbytes'])
          if rc != 0:
            raise RuntimeError(f"cudaMemset {n} rc={rc}")
    finally:
      self._pop()

  def _free_graph_resources(self) -> None:
    """释放 CUDA Graph 路径资源。__init__ 半初始化失败与 close() 共用。
    用 getattr 防御: 可能在 stream 已建、pinned 部分分配时被调用。"""
    ge = getattr(self, '_graph_exec', None)
    if ge is not None:
      self.cudart.cudaGraphExecDestroy(ctypes.c_void_p(ge))
      self._graph_exec = None
    for d in getattr(self, '_pinned_in', {}).values():
      self.cudart.cudaFreeHost(ctypes.c_void_p(d['ptr']))
    for d in getattr(self, '_pinned_out', {}).values():
      self.cudart.cudaFreeHost(ctypes.c_void_p(d['ptr']))
    self._pinned_in, self._pinned_out = {}, {}
    stream = getattr(self, '_stream', None)
    if stream is not None and stream.value:
      self.cudart.cudaStreamDestroy(stream)
      stream.value = None

  def close(self):
    self._free_graph_resources()
    for v in self.io.values():
      self.cudart.cudaFree(v['dev'])

  def __del__(self):
    try:
      self.close()
    except Exception:
      pass


if __name__ == '__main__':
  import sys
  import time
  plan = sys.argv[1] if len(sys.argv) > 1 else \
    '/data/openpilot_c3/openpilot/selfdrive/modeld/models/big_driving_supercombo_trt.plan'
  r = TrtRunner(plan)
  inputs = {}
  for n in r.input_names:
    shape = r.io[n]['shape']
    inputs[n] = np.random.randn(*shape).astype(r.io[n]['npdt'])
    if n in ('img', 'big_img'):
      inputs[n] = np.random.randint(0, 255, shape).astype(r.io[n]['npdt'])
  for _ in range(3):
    out = r.run_np(inputs)
  t0 = time.perf_counter()
  for _ in range(10):
    out = r.run_np(inputs)
  print(f'10 runs avg {(time.perf_counter()-t0)*100:.1f}ms')
  print('CUDA Graph active:', r._graph_exec is not None)
  if isinstance(out, dict):
    for n, v in out.items():
      print(f'out {n}: shape {v.shape} sample {v.ravel()[:6]}')
  else:
    print('out shape:', out.shape, 'sample:', out[:6])
  r.close()