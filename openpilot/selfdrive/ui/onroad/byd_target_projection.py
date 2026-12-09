"""Project D9 ground obstacles onto the cropped front camera image."""

from dataclasses import dataclass
import json
from pathlib import Path
import re

import numpy as np

from openpilot.common.transformations.transformations import axis_angle_to_rot


INTRINSICS = Path('/osdata/dimwcfg/camera_inner_para')
EXTRINSICS = Path('/appdata/algorithm/D9_X2/calibration')
CODEC = Path('/dimw/config/imageCodec/cameraImageCodec_config_mr_x2.json')


def _scalar_fields(path):
  return dict(re.findall(r'^(\w+):\s+(-?[\d.]+)[ \t]*(?:#.*)?$', path.read_text(), re.MULTILINE))


@dataclass(frozen=True)
class CameraProjection:
  rotation: np.ndarray
  translation: np.ndarray
  focal: np.ndarray
  center: np.ndarray
  distortion: np.ndarray
  size: tuple[int, int]

  @classmethod
  def load(cls, wide):
    sensor = 'camera_front_wideleft' if wide else 'camera_front_far'
    topic = 'cameraFrontWideLeft' if wide else 'cameraFrontNarrow'
    channels = json.loads(CODEC.read_text())['ImageCodecConfig']
    crop = next(ch for device in channels for ch in device['codecChannelList']
                if ch['ImageCodecTopicName'].rsplit('/', 1)[-1] == topic and ch['encodeFormat'] == 'yuv')
    size = (crop['outputWidth'], crop['outputHeight'])
    origin = np.array([crop['outputTailerX0'], crop['outputTailerY0']])
    if tuple(np.array([crop['outputTailerX1'], crop['outputTailerY1']]) - origin) != size:
      raise ValueError('Unexpected D9 front camera crop')

    intrinsics = _scalar_fields(INTRINSICS / f'{sensor}.yaml')
    reference = 'camera_front_wide' if wide else sensor
    extrinsics = (EXTRINSICS / f'{reference}.yaml').read_text()
    vectors = dict(re.findall(r'^(r_s2b|t_s2b):[^\n]*\n[ \t]*\[([^\]]+)\]', extrinsics, re.MULTILINE))
    rodrigues = np.fromstring(vectors['r_s2b'], sep=',')
    translation = np.fromstring(vectors['t_s2b'], sep=',')
    angle = np.linalg.norm(rodrigues)
    if rodrigues.size != 3 or translation.size != 3 or not np.isfinite([*rodrigues, *translation]).all() or angle <= 0:
      raise ValueError('Invalid D9 front camera extrinsics')
    rotation = axis_angle_to_rot(rodrigues / angle, angle)
    if wide:
      # The UI consumes front_wideleft, while the body calibration is for front_wide.
      # Use their stereo baseline and the reference orientation for this projected box.
      stereo = _scalar_fields(INTRINSICS / f'{sensor}_extrinsics.yaml')
      translation[1] += float(stereo['baseline']) / 1000.0

    focal = np.array([float(intrinsics[k]) for k in ('fx', 'fy')])
    center = np.array([float(intrinsics[k]) for k in ('cx', 'cy')]) - origin
    distortion = np.array([1.0] + [float(intrinsics[f'kc{i}']) for i in range(2, 6)])
    return cls(rotation, translation, focal, center, distortion, size)

  def ground_box(self, position, dimensions):
    x, y, _ = position
    length, width, height = dimensions
    if not np.isfinite([x, y, length, width, height]).all() or min(length, width, height) <= 0:
      return None
    corners = np.array([[x + dx, y + dy, z] for dx in (-length / 2, length / 2)
                        for dy in (-width / 2, width / 2) for z in (0.0, height)])
    view = (corners - self.translation) @ self.rotation
    if np.min(view[:, 2]) <= 0.05:
      return None
    radius = np.linalg.norm(view[:, :2], axis=1)
    theta = np.arctan2(radius, view[:, 2])
    radial = theta * np.polynomial.polynomial.polyval(theta**2, self.distortion)
    image = view[:, :2] * (radial / np.maximum(radius, 1e-9))[:, None] * self.focal + self.center
    left, top = np.maximum(image.min(axis=0), 0) / self.size
    right, bottom = np.minimum(image.max(axis=0), self.size) / self.size
    if left < right and top < bottom:
      return left, top, right, bottom
    return None
