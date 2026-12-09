#!/usr/bin/env python3
"""TrtModelState: TensorRT backend for the big driving model on the on-board GPU.

tinygrad's CUDA path needs ~273 ms per frame for the 765 MB big model (5 Hz),
which is unusable while driving. TensorRT's FP16 engine does the same forward
pass in ~33 ms (24 Hz), so when a serialized plan is present we run it here and
keep the rest of modeld untouched.

Interface is deliberately identical to ModelState:
  __init__(cam_w, cam_h, usbgpu, pkl_path=None, plan_path=None, metadata_path=None)
  run(bufs, transforms, inputs, prepare_only) -> dict | None
  reset()
  .vision_input_names / .usbgpu / .frame_skip / .output_slices

Warp runs on the GPU inside the TrtRunner's own CUDA context (warp_kernel.cu,
loaded via gpu_warp.py) when libgpuwarp.so is present, writing the warped planes
straight into the engine's new_img device buffer; OpenCV on the CPU stays as the
automatic fallback so nothing here touches tinygrad's CUDA context either way.
"""
import ctypes
import json
import os

import cv2
import numpy as np

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.modeld.parse_model_outputs import Parser
from openpilot.selfdrive.modeld.trt_runner import TrtRunner
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

MODEL_W, MODEL_H = 512, 256


def nv12_copy_size(stride: int, y_height: int, uv_height: int) -> int:
  """Byte size of an NV12 frame's Y+UV planes (the helper compile_modeld dropped)."""
  return stride * y_height + stride * uv_height


def metadata_path_for(plan_path) -> str:
  return str(plan_path).rsplit('.', 1)[0] + '_meta.json'


def save_metadata(metadata: dict, path: str) -> None:
  """Persist input_shapes/output_slices so startup never has to load the pkl."""
  value = {
    'input_shapes': {k: list(v) for k, v in metadata['input_shapes'].items()},
    'output_slices': {k: [int(v.start), int(v.stop)] for k, v in metadata['output_slices'].items()},
  }
  with open(path, 'w', encoding='utf-8') as f:
    json.dump(value, f, sort_keys=True)


def load_metadata(path: str) -> dict:
  with open(path, encoding='utf-8') as f:
    raw = json.load(f)
  return {
    'input_shapes': {k: tuple(v) for k, v in raw['input_shapes'].items()},
    'output_slices': {k: slice(v[0], v[1]) for k, v in raw['output_slices'].items()},
  }


class TrtModelState:
  prev_desire: np.ndarray

  def __init__(self, cam_w: int, cam_h: int, usbgpu: bool = False,
               pkl_path=None, plan_path=None, metadata_path=None, frame_skip=None,
               reverse_frames: bool = False):
    if plan_path is None:
      raise ValueError('TrtModelState requires plan_path')
    self.usbgpu = usbgpu
    # Some exports pack the vision input as [newest, oldest] instead of
    # [oldest, newest]; the wrong order reads as backward motion and makes the
    # model brake to a standstill while every shape stays valid.
    self.reverse_frames = reverse_frames
    self.cam_w, self.cam_h = cam_w, cam_h
    self.plan_path = str(plan_path)
    self.trt = TrtRunner(self.plan_path)

    md = load_metadata(metadata_path or metadata_path_for(plan_path))
    self.input_shapes = md['input_shapes']
    self.output_slices = md['output_slices']
    self.vision_input_names = [k for k in self.input_shapes if 'img' in k]
    # stateful 契约(上游导航模型, 如 N16): new_img/state_*/nav_map/navigation 为显式
    # 输入, next_state_* 为显式输出, 状态轮转由 graph 内部完成(next_state 等价于
    # eGPU runtime 的原地别名)。视觉缓冲仍走 img/big_img 两个相机流。
    self.stateful = 'new_img' in self.input_shapes
    if self.stateful:
      self.vision_input_names = ['img', 'big_img']

    self.parser = Parser()
    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    # frame_skip is overridable: the buffer/context convention must match the
    # model, and picking it wrong silently collapses the plan to ~0 m even
    # though every tensor shape stays valid.
    self.frame_skip = int(frame_skip or (ModelConstants.MODEL_RUN_FREQ // ModelConstants.MODEL_CONTEXT_FREQ))

    self.nv12 = get_nv12_info(cam_w, cam_h)
    self.stride, self.y_h, self.uv_h, self._size = self.nv12
    self.frame_copy_size = nv12_copy_size(self.stride, self.y_h, self.uv_h)
    self.model_dtypes = {n: self.trt.io[n]['npdt'] for n in self.trt.input_names}
    # warp 目标缓冲(两路共用, uint8 与引擎 new_img/img 输入一致), 免去每帧
    # concatenate/stack 的多次分配拷贝
    self._warp_scratch = (np.empty((MODEL_H, MODEL_W), dtype=np.uint8),
                          np.empty((MODEL_H // 2, MODEL_W // 2), dtype=np.uint8),
                          np.empty((MODEL_H // 2, MODEL_W // 2), dtype=np.uint8))

    # GPU warp 默认关闭, 仅 stateful 模式启用(new_img 输入)
    self._gpu_warp = None
    self._gpu_warp_msg = 'CPU warp'
    if self.stateful:
      self.state_names = [k for k in self.input_shapes if k.startswith('state_')]
      # 状态回环走设备侧: next_state_* 输出留在显存, 每帧 execute 前 D2D 回填
      # state_* 输入, 不再经过宿主(原路径每帧 ~8.5MB D2H + H2D 两趟拷贝)。
      # 只有 dtype/shape 与输出完全一致的输入才可回环; state_img_q 是
      # uint8 输入/float32 输出, 只能继续宿主缓存。
      self.feedback_pairs = {
        k: 'next_' + k for k in self.state_names
        if k in self.trt.input_names and ('next_' + k) in self.trt.output_names
        and self.trt.io[k]['npdt'] == self.trt.io['next_' + k]['npdt']
        and self.trt.io[k]['shape'] == self.trt.io['next_' + k]['shape']
      }
      self.trt.feedback_pairs = self.feedback_pairs
      self.trt.d2h_outputs = set(self.trt.output_names) - set(self.feedback_pairs.values())
      self.state = {k: np.zeros(self.input_shapes[k], dtype=self.model_dtypes[k])
                    for k in self.state_names if k not in self.feedback_pairs}
      # MapInput 只在 model.views 里有 nav_map 时才喂导航栅格/指令(modeld L651 注入 inputs)
      self.views = {k: np.zeros(self.input_shapes[k], dtype=self.model_dtypes[k])
                    for k in ('nav_map', 'navigation') if k in self.input_shapes}
      self._new_img = np.zeros(self.input_shapes['new_img'], dtype=self.model_dtypes['new_img'])
      # GPU warp: 相机帧透视变换挪进 GPU, 结果直写引擎 new_img 设备缓冲
      # (run_np 因此跳过 new_img 的 H2D)。库缺失/初始化失败自动回 CPU。
      if os.environ.get('MODEL_GPU_WARP', '1') != '0':
        try:
          from openpilot.selfdrive.modeld.gpu_warp import GpuWarp
          lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'libgpuwarp.so')
          if os.path.isfile(lib):
            binding = self.trt.io['new_img']
            if binding['npdt'] not in (np.uint8, np.float16):
              raise TypeError(f"GPU warp does not support new_img dtype {binding['npdt']}")
            self._gpu_warp = GpuWarp(self.trt, lib)
            if binding['npdt'] == np.float16:
              # Kernels pack bytes; each byte must be converted to an FP16 value, not reinterpreted.
              cast_path = os.path.join(os.path.dirname(lib), 'libbyd_warp_cast.so')
              self._warp_cast = ctypes.CDLL(cast_path)
              self._warp_cast.byd_cast_u8_half.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
              self._warp_cast.byd_cast_u8_half.restype = ctypes.c_int
              self._gpu_warp._mapped_ok = False
              self.trt._push()
              try:
                self._warp_u8_dev = self.trt._cuda_malloc(self._new_img.size)
              finally:
                self.trt._pop()
            self.trt.skip_h2d.add('new_img')
            self._gpu_warp_msg = 'GPU warp (warp_kernel.cu)'
          else:
            self._gpu_warp_msg = 'CPU warp (libgpuwarp.so missing)'
        except Exception:
          self._gpu_warp = None
          cloudlog.exception('GPU warp init failed, CPU warp stays')
    else:
      img_shp = self.input_shapes['img']            # (1, 12, 128, 256) -> 2 frames
      n_frames = img_shp[1] // 6
      fb = self.input_shapes['features_buffer']
      self.feat_dim = int(np.prod(fb[2:]))
      dp = self.input_shapes['desire_pulse']

      self.img_buf_shape = (self.frame_skip * (n_frames - 1) + 1, 6, img_shp[2], img_shp[3])
      self.img_q = np.zeros(self.img_buf_shape, dtype=np.uint8)
      self.big_q = np.zeros(self.img_buf_shape, dtype=np.uint8)
      self.feat_q = np.zeros((self.frame_skip * fb[1], fb[0], self.feat_dim), dtype=np.float32)
      self.desire_q = np.zeros((self.frame_skip * dp[1], dp[0], dp[2]), dtype=np.float32)
      self.prev_feat = np.zeros((1, self.feat_dim), dtype=np.float32)

    log = ('big model TRT backend ready: plan=%s skip=%d feat_dim=%d%s warp=%s' %
           (os.path.basename(self.plan_path), self.frame_skip,
            self.feat_dim if not self.stateful else int(np.prod(self.input_shapes['state_feat_q'][2:])),
            ' stateful' if self.stateful else '', self._gpu_warp_msg))
    try:
      cloudlog.warning(log)
    except Exception:
      print(log)

  # ------------------------------------------------------------------ helpers
  def slice_outputs(self, model_outputs: np.ndarray, output_slices: dict[str, slice]) -> dict[str, np.ndarray]:
    return {k: model_outputs[np.newaxis, v] for k, v in output_slices.items()}

  def _warp(self, frame_buf, M, out, src_stride=None, src_uv_offset=None):
    """NV12 -> 6 平面 [Y00,Y10,Y01,Y11,U,V] (uint8), 原地写入 out (6,H/2,W/2)。"""
    W, H = self.cam_w, self.cam_h
    src_stride = src_stride or self.stride
    src_uv_offset = src_uv_offset if src_uv_offset is not None else src_stride * self.y_h
    y_h = src_uv_offset // src_stride
    mw, mh = MODEL_W, MODEL_H
    y = frame_buf[:src_uv_offset].reshape(y_h, src_stride)
    uv_h = (len(frame_buf) - src_uv_offset) // src_stride
    uv = frame_buf[src_uv_offset:src_uv_offset + uv_h * src_stride].reshape(uv_h, src_stride)
    # transforms carry OUTPUT->INPUT (model->camera); cv2 wants the inverse.
    # Before extrinsics arrive the matrix is all-zero -> singular, so skip.
    if np.count_nonzero(M) == 0:
      out[:] = 0
      return
    M_inv = np.linalg.inv(M)
    M_uv = M_inv * np.array([[1.0, 1.0, 0.5], [1.0, 1.0, 0.5], [2.0, 2.0, 1.0]], dtype=np.float32)
    ys, us, vs = self._warp_scratch
    cv2.warpPerspective(y[:H, :W], M_inv, (mw, mh), dst=ys, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    cv2.warpPerspective(uv[:y_h // 2, :W:2], M_uv, (mw // 2, mh // 2), dst=us, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    cv2.warpPerspective(uv[:y_h // 2, 1:W:2], M_uv, (mw // 2, mh // 2), dst=vs, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    Hh, Ww = mh // 2, mw // 2
    out[0] = ys[0:mh:2, 0::2]
    out[1] = ys[1:mh:2, 0::2]
    out[2] = ys[0:mh:2, 1::2]
    out[3] = ys[1:mh:2, 1::2]
    out[4] = us.reshape(Hh, Ww)
    out[5] = vs.reshape(Hh, Ww)

  def _warp_gpu(self, buf, frame_buf, transform, cam_idx):
    """GPU 版 _warp: 结果直写引擎 new_img 设备缓冲。调用方需已 push CUDA context。
    输出布局与 _new_img 一致: [cam][6 平面][128 行][256 列], 平面字节偏移 =
    cam_idx * 196608 + p * 32768。"""
    out_dev = getattr(self, '_warp_u8_dev', self.trt.io['new_img']['dev'])
    out_w, out_h = MODEL_W // 2, MODEL_H // 2
    cam_bytes = 6 * out_w * out_h
    if np.count_nonzero(transform) == 0:
      # extrinsics 未到(全零矩阵奇异): 与 CPU 路径一样整块置零
      rc = self.trt.cudart.cudaMemset(ctypes.c_void_p(out_dev + cam_idx * cam_bytes), 0, cam_bytes)
      if rc != 0:
        raise RuntimeError(f'cudaMemset new_img[{cam_idx}] rc={rc}')
      return
    src_stride = getattr(buf, 'stride', None) or self.stride
    src_uv_offset = getattr(buf, 'uv_offset', None)
    if src_uv_offset is None:
      src_uv_offset = src_stride * self.y_h
    self._gpu_warp.warp_camera(cam_idx, frame_buf, src_stride, src_uv_offset,
                               self.cam_w, self.cam_h, transform,
                               out_dev, cam_idx * cam_bytes, out_w, out_h)

  def _sample_skip(self, buf):
    return buf[::self.frame_skip].reshape(1, -1)

  def _sample_desire(self, buf):
    b = buf.reshape(-1, self.frame_skip, *buf.shape[1:])
    return b.max(1).reshape(1, -1)

  # --------------------------------------------------------------------- API
  def reset(self):
    self.prev_desire[:] = 0
    if self.stateful:
      for buf in self.state.values():
        buf.fill(0)
      for buf in self.views.values():
        buf.fill(0)
      # 回环状态在设备侧: 输入+输出两端缓冲都要归零, 首帧状态才是 0
      self.trt.zero_device_feedback()
      return
    self.img_q[:] = 0
    self.big_q[:] = 0
    self.feat_q[:] = 0
    self.desire_q[:] = 0
    self.prev_feat[:] = 0

  def run(self, bufs, transforms, inputs, prepare_only=False):
    if self.stateful:
      return self._run_stateful(bufs, transforms, inputs, prepare_only)
    _frame_n = len(bufs['img'].data)
    frame_buf = np.frombuffer(bufs['img'].data, dtype=np.uint8, count=_frame_n)
    big_frame_buf = np.frombuffer(bufs['big_img'].data, dtype=np.uint8, count=len(bufs['big_img'].data))

    inputs['desire_pulse'][0] = 0
    desire = np.where(inputs['desire_pulse'] - self.prev_desire > .99, inputs['desire_pulse'], 0)
    self.prev_desire[:] = inputs['desire_pulse']

    self.img_q[:-1] = self.img_q[1:]
    self._warp(frame_buf, transforms['img'], self.img_q[-1],
               getattr(bufs['img'], 'stride', None), getattr(bufs['img'], 'uv_offset', None))
    self.big_q[:-1] = self.big_q[1:]
    self._warp(big_frame_buf, transforms['big_img'], self.big_q[-1],
               getattr(bufs['big_img'], 'stride', None), getattr(bufs['big_img'], 'uv_offset', None))
    self.feat_q[:-1] = self.feat_q[1:]
    self.feat_q[-1] = self.prev_feat.reshape(1, 1, -1)
    self.desire_q[:-1] = self.desire_q[1:]
    self.desire_q[-1] = desire.reshape(1, 1, -1)

    if prepare_only:
      return None

    d = self.model_dtypes
    img_frames = self._sample_skip(self.img_q)
    big_frames = self._sample_skip(self.big_q)
    if self.reverse_frames:
      img_frames = img_frames[::-1]
      big_frames = big_frames[::-1]
    trt_inputs = {
      # this plan embeds the /255 normalization internally: raw 0..255 values
      # cast straight to fp16. Feeding /255-squashed values makes every frame
      # look identical to the model -> trajectory never reacts to the camera.
      'img': img_frames.reshape(self.input_shapes['img']).astype(d['img']),
      'big_img': big_frames.reshape(self.input_shapes['big_img']).astype(d['big_img']),
      'desire_pulse': self._sample_desire(self.desire_q).reshape(self.input_shapes['desire_pulse']).astype(d['desire_pulse']),
      'features_buffer': self._sample_skip(self.feat_q).reshape(self.input_shapes['features_buffer']).astype(d['features_buffer']),
      'traffic_convention': np.asarray(inputs['traffic_convention'], dtype=d['traffic_convention']).reshape(1, 2),
      'action_t': np.asarray(inputs['action_t'], dtype=d['action_t']).reshape(1, 2),
    }
    model_output = self.trt.run_np(trt_inputs)

    if not np.all(np.isfinite(model_output)):
      raise RuntimeError('TRT model output is not finite')
    outputs_dict = self.parser.parse_outputs(self.slice_outputs(model_output, self.output_slices))
    self.prev_feat[:] = model_output[self.output_slices['hidden_state']]
    if os.environ.get('SEND_RAW_PRED'):
      outputs_dict['raw_pred'] = model_output.copy()
    return outputs_dict

  def _run_stateful(self, bufs, transforms, inputs, prepare_only=False):
    frame_buf = np.frombuffer(bufs['img'].data, dtype=np.uint8, count=len(bufs['img'].data))
    big_frame_buf = np.frombuffer(bufs['big_img'].data, dtype=np.uint8, count=len(bufs['big_img'].data))

    if prepare_only:
      return None

    inputs['desire_pulse'][0] = 0
    desire = np.where(inputs['desire_pulse'] - self.prev_desire > .99, inputs['desire_pulse'], 0)
    self.prev_desire[:] = inputs['desire_pulse']

    main_out = self._new_img[0]
    wide_out = self._new_img[1]
    if self._gpu_warp is not None:
      self.trt._push()
      try:
        self._warp_gpu(bufs['img'], frame_buf, transforms['img'], 0)
        self._warp_gpu(bufs['big_img'], big_frame_buf, transforms['big_img'], 1)
        if hasattr(self, '_warp_u8_dev'):
          rc = self._warp_cast.byd_cast_u8_half(self._warp_u8_dev, self.trt.io['new_img']['dev'], self._new_img.size)
          if rc:
            raise RuntimeError(f'GPU warp FP16 conversion failed: {rc}')
        # Warp kernels use the default stream; TRT Graph uses a nonblocking stream.
        if (rc := self._gpu_warp.lib.gpuw_sync()):
          raise RuntimeError(f'GPU warp synchronization failed: {rc}')
      except Exception:
        # 单帧失败即永久回退 CPU: 恢复 new_img 的 H2D 上传并补跑本帧 CPU warp
        cloudlog.exception('GPU warp failed, falling back to CPU warp')
        self._gpu_warp = None
        self._gpu_warp_msg = 'CPU warp (GPU failed)'
        self.trt.skip_h2d.discard('new_img')
        self._warp(frame_buf, transforms['img'], main_out,
                   getattr(bufs['img'], 'stride', None), getattr(bufs['img'], 'uv_offset', None))
        self._warp(big_frame_buf, transforms['big_img'], wide_out,
                   getattr(bufs['big_img'], 'stride', None), getattr(bufs['big_img'], 'uv_offset', None))
      finally:
        self.trt._pop()
    else:
      self._warp(frame_buf, transforms['img'], main_out,
                 getattr(bufs['img'], 'stride', None), getattr(bufs['img'], 'uv_offset', None))
      self._warp(big_frame_buf, transforms['big_img'], wide_out,
                 getattr(bufs['big_img'], 'stride', None), getattr(bufs['big_img'], 'uv_offset', None))

    d = self.model_dtypes
    trt_inputs = {
      # 与 jetlink warp 同构: 每相机 6 平面 [Y00,Y10,Y01,Y11,U,V], dim0=[主相机, 广角]
      'new_img': self._new_img,
      'desire': desire.reshape(-1).astype(d['desire']),
      'traffic_convention': np.asarray(inputs['traffic_convention'], dtype=d['traffic_convention']).reshape(1, 2),
      'action_t': np.asarray(inputs['action_t'], dtype=d['action_t']).reshape(1, 2),
    }
    # 非回环状态(state_img_q): 缓存已是引擎 dtype, 零拷贝引用
    trt_inputs.update(self.state)
    # 导航输入由 modeld 主循环注入(MapInput); 无路由/无栅格时保持 0, 与 fill_inputs 一致
    if self.views:
      self.views['nav_map'].fill(0)
      self.views['navigation'].fill(0)
      nav_map = inputs.get('nav_map')
      if nav_map is not None:
        self.views['nav_map'][0, 0] = np.asarray(nav_map).reshape(self.input_shapes['nav_map'][2:])
      navigation = inputs.get('navigation')
      if navigation is not None:
        self.views['navigation'][0, :] = np.asarray(navigation, dtype=d['navigation']).reshape(-1)
      trt_inputs['nav_map'] = self.views['nav_map']
      trt_inputs['navigation'] = self.views['navigation']

    result = self.trt.run_np(trt_inputs)
    model_output = result['outputs']
    if not np.all(np.isfinite(model_output)):
      raise RuntimeError('TRT model output is not finite')
    outputs_dict = self.parser.parse_outputs(self.slice_outputs(model_output, self.output_slices))
    # 循环状态回填: 回环状态由 runner 在设备侧 D2D 完成, 只有宿主缓存
    # 状态(state_img_q, float32 输出 -> uint8 输入)需要回填
    for k, buf in self.state.items():
      np.copyto(buf, result['next_' + k].reshape(buf.shape).astype(buf.dtype))
    if os.environ.get('SEND_RAW_PRED'):
      outputs_dict['raw_pred'] = model_output.copy()
    return outputs_dict

  def warmup(self) -> None:
    # First eager inference copies next_state_* into state_* on device.
    # cudaMalloc does not initialize either end of this feedback loop.
    self.reset()
    # Random frames, never zeros: the model emits inf/NaN on all-zero input and
    # prev_feat feeds back into features_buffer, poisoning every later frame.
    dummy = {k: np.random.randint(0, 255, self.frame_copy_size, dtype=np.uint8)
             for k in self.vision_input_names}
    eye = np.eye(3, dtype=np.float32)
    dims = {'desire_pulse': ModelConstants.DESIRE_LEN, 'traffic_convention': 2, 'action_t': 2}
    self.run(dummy, {k: eye for k in self.vision_input_names},
             {k: np.zeros(v, dtype=np.float32) for k, v in dims.items()})
    self.reset()
