#!/usr/bin/env python3
"""镜头径向畸变标定 — 直线拉直度法(无需棋盘格):
行车记录仪广角把真实直线拍成微弯曲线。从素材抽帧提取直线段亚像素点链,
网格搜索 Brown 径向系数 k1,k2, 最小化"去畸变后残余弯曲(矢高比)"。
输出: k1,k2 (归一化半径 r̂ = 像素偏移/(W/2), 无量纲, 分辨率无关)
用法: python3 lens_calib.py <video> [输出文件=/tmp/lens_k.txt]
结果以 ROAD_LENS_K="k1,k2" 环境变量形式喂给 camera.py, 与 warp LUT 复合(零运行时开销)。
"""
import sys
import numpy as np
import cv2 as cv

VIDEO = sys.argv[1] if len(sys.argv) > 1 else "/data/videos/kuaisulu.mp4"
OUT = sys.argv[2] if len(sys.argv) > 2 else "/tmp/lens_k.txt"
CAL_W, CAL_H = 960, 540          # 标定处理分辨率 (k 无量纲)
STEP_S = 5                        # 每 5s 抽 1 帧
MAX_FRAMES = 36
MIN_SEG_LEN = 140                 # 候选段最短像素长(标定分辨率下)
MIN_SEGS = 40                     # 有效段总数下限
SAG_LO, SAG_HI = 0.002, 0.08      # 可用段矢高比区间: 太直无信息, 太弯是弯道/圆角


def subpixel_chain(gray, gx, gy, seg):
  """沿 Hough 候选段取法向梯度亚像素点链(段中 84% 区间, 端点避开交叉噪声)."""
  x1, y1, x2, y2 = [float(v) for v in seg]
  L = np.hypot(x2 - x1, y2 - y1)
  ux, uy = (x2 - x1) / L, (y2 - y1) / L
  nx, ny = -uy, ux
  pad = max(6.0, L * 0.08)
  ts = np.arange(pad, L - pad, 6.0)
  H, W = gray.shape
  pts = []
  for t in ts:
    cx, cy = x1 + ux * t, y1 + uy * t
    ks = np.arange(-6, 7)
    pxs = np.round(cx + nx * ks).astype(int)
    pys = np.round(cy + ny * ks).astype(int)
    ok = (pxs >= 2) & (pxs < W - 2) & (pys >= 2) & (pys < H - 2)
    if ok.sum() < len(ks):
      continue
    mags = np.abs(gx[pys[ok], pxs[ok]]) + np.abs(gy[pys[ok], pxs[ok]])
    if mags.max() < 60:
      continue
    bi = int(np.argmax(mags))
    d = 0.0
    if 0 < bi < len(mags) - 1:
      den = mags[bi - 1] - 2 * mags[bi] + mags[bi + 1]
      if abs(den) > 1e-6:
        d = float(np.clip(0.5 * (mags[bi - 1] - mags[bi + 1]) / den, -1, 1))
    sub = (ks[0] + bi + d) if ok[bi] else float(ks[ok][bi])
    pts.append((cx + nx * sub, cy + ny * sub))
  return np.array(pts)


def sag_ratio(chain, k1, k2):
  """点链去畸变(Newton 4 步)后与弦线的矢高比. chain: Nx2 像素坐标."""
  W2 = CAL_W / 2.0
  u = (chain[:, 0] - W2) / W2
  v = (chain[:, 1] - W2) / W2   # v 同用 W2 归一, 与 camera.py LUT 复合公式一致
  uw, vw = u.copy(), v.copy()
  for _ in range(4):
    r2 = uw * uw + vw * vw
    f = 1.0 + k1 * r2 + k2 * r2 * r2
    uw = u / f
    vw = v / f
  ax, ay = uw[-1] - uw[0], vw[-1] - vw[0]
  Ln = np.hypot(ax, ay)
  if Ln < 1e-6:
    return None
  # 法向偏差矢高: max(|cross|) / 弦长
  cross = (uw - uw[0]) * ay - (vw - vw[0]) * ax
  return float(np.abs(cross).max() / Ln)


def main():
  cap = cv.VideoCapture(VIDEO)
  if not cap.isOpened():
    print("OPEN_FAIL", VIDEO)
    return 1
  fps = cap.get(cv.CAP_PROP_FPS) or 30.0
  total = int(cap.get(cv.CAP_PROP_FRAME_COUNT) or 0)
  step = max(1, int(fps * STEP_S))
  segs = []   # (chain Nx2, pre_sag)
  n_frames = 0
  idx = 0
  while n_frames < MAX_FRAMES:
    if total and idx >= total:
      break
    cap.set(cv.CAP_PROP_POS_FRAMES, idx)
    ok, frame = cap.read()
    if not ok:
      break
    img = cv.resize(frame, (CAL_W, CAL_H))
    gray = cv.cvtColor(img, cv.COLOR_BGR2GRAY)
    g = cv.GaussianBlur(gray, (5, 5), 1.2)
    gx = cv.Sobel(g, cv.CV_32F, 1, 0, 3)
    gy = cv.Sobel(g, cv.CV_32F, 0, 1, 3)
    e = cv.Canny(gray, 50, 150)
    lines = cv.HoughLinesP(e, 1, np.pi / 180, 80, minLineLength=MIN_SEG_LEN, maxLineGap=12)
    if lines is not None:
      for seg in lines[:, 0]:
        chain = subpixel_chain(gray, gx, gy, seg)
        if len(chain) < 15:
          continue
        s0 = sag_ratio(chain, 0.0, 0.0)
        if s0 is None or not (SAG_LO < s0 < SAG_HI):
          continue
        segs.append(chain)
    n_frames += 1
    idx += step
  cap.release()
  print(f"frames={n_frames} segs={len(segs)}")
  if len(segs) < MIN_SEGS:
    print("NOT_ENOUGH_SEGS")
    return 1
  pre = np.mean([sag_ratio(s, 0.0, 0.0) for s in segs])

  def cost(k1, k2):
    tot = 0.0
    for s in segs:
      r = sag_ratio(s, k1, k2)
      tot += 0.0 if r is None else r * r
    return tot

  # 粗网格 + 3 轮细化
  k1s = np.linspace(-0.30, 0.02, 23)
  k2s = np.linspace(-0.04, 0.04, 17)
  best = (0.0, 0.0, cost(0.0, 0.0))
  for rnd in range(4):
    for k1 in k1s:
      for k2 in k2s:
        c = cost(k1, k2)
        if c < best[2]:
          best = (k1, k2, c)
    k1c, k2c, _ = best
    span1, span2 = (k1s[1] - k1s[0]), (k2s[1] - k2s[0])
    k1s = np.linspace(k1c - span1, k1c + span1, 11)
    k2s = np.linspace(k2c - span2, k2c + span2, 11)
  k1b, k2b, cb = best
  post = np.mean([sag_ratio(s, k1b, k2b) for s in segs])
  print(f"BEST k1={k1b:+.4f} k2={k2b:+.4f} cost={cb:.6f}")
  print(f"sag_pre_mean={pre:.4f} sag_post_mean={post:.4f} 改善={100 * (1 - post / pre):.1f}%")
  open(OUT, "w").write(f"{k1b:.5f},{k2b:.5f}\n")
  print("WROTE", OUT)

  # 前后对比图: 中段一帧 + 去畸变网格
  cap = cv.VideoCapture(VIDEO)
  cap.set(cv.CAP_PROP_POS_FRAMES, int((total or 0) * 0.5))
  ok, frame = cap.read()
  cap.release()
  if ok:
    img = cv.resize(frame, (CAL_W, CAL_H))
    W2 = CAL_W / 2.0
    mx = np.arange(CAL_W, dtype=np.float32) - W2
    my = np.arange(CAL_H, dtype=np.float32) - W2
    uu, vv = np.meshgrid(mx / W2, my / W2)
    # 去畸变 LUT(目标=理想, 采样=畸变): Newton 逆解采样坐标
    su, sv = uu.copy(), vv.copy()
    for _ in range(5):
      rr = su * su + sv * sv
      ff = 1.0 + k1b * rr + k2b * rr * rr
      su, sv = uu / ff, vv / ff
    mapx = (su * W2 + W2).astype(np.float32)
    mapy = (sv * W2 + W2).astype(np.float32)
    und = cv.remap(img, mapx, mapy, cv.INTER_LINEAR)
    for a in range(0, CAL_W, 60):
      cv.line(und, (a, 0), (a, CAL_H), (0, 255, 0), 1)
      cv.line(img, (a, 0), (a, CAL_H), (0, 255, 0), 1)
    for b in range(0, CAL_H, 60):
      cv.line(und, (0, b), (CAL_W, b), (0, 255, 0), 1)
      cv.line(img, (0, b), (CAL_W, b), (0, 255, 0), 1)
    cv.putText(img, "BEFORE", (10, 30), cv.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)
    cv.putText(und, "AFTER", (10, 30), cv.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
    cv.imwrite("/tmp/lens_before_after.png", np.hstack([img, und]))
    print("WROTE /tmp/lens_before_after.png")
  return 0


if __name__ == "__main__":
  sys.exit(main())
