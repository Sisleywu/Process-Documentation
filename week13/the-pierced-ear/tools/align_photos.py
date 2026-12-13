#!/usr/bin/env python3
"""
align_photos.py — 把每次重新摆放/拍摄的耳朵照片对齐到同一画面（耳朵轮廓重合），
并裁切、缩小为适合网页的尺寸。

为什么需要：实拍照片里耳朵的位置/大小/角度每张都略有不同，直接切换会"跳"。
这个脚本以耳朵的外轮廓为基准做相似变换（平移+缩放+旋转）对齐，
所以切换时耳朵保持不动，只有管子在变。

依赖：pip install opencv-python numpy scipy pillow

用法（处理一整套照片，生成新的画面参数 frame.json）：
  python3 tools/align_photos.py --src "Ear Pics" --out images/aligned \
      --order clean full wounded --names clean full wounded --ref full --height 1800 --format webp

补拍一张，对齐到现有画面（沿用 frame.json，图层和热区坐标都不用改）：
  python3 tools/align_photos.py --src "Ear Pics" --out images/ear --order clean --names clean --ref 12 \
      --frame images/frame.json --format webp

要求：照片是去好背景的透明 PNG（和现在的素材一样），耳朵占主体。
"""
import argparse, json, os, sys
import cv2
import numpy as np
from scipy.optimize import minimize

WORK = 0.1  # 用于估计对齐参数的工作缩放


def load_rgba(path):
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if im is None:
        sys.exit(f"读不到图片: {path}")
    if im.ndim == 2 or im.shape[2] == 3:
        sys.exit(f"{path} 没有透明通道，请先抠图导出透明 PNG")
    return im


def body_mask(alpha):
    """耳朵主体：用开运算去掉细长的管子，只留下耳朵本体。"""
    m = (alpha > 128).astype(np.uint8)
    r = max(3, int(round(0.075 * np.sqrt(m.sum()))))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    o = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    n, lab, st, _ = cv2.connectedComponentsWithStats(o)
    if n < 2:
        return m
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    return ((lab == i) & (m > 0)).astype(np.uint8)


def sim(p):
    s, th, tx, ty = p
    c, sn = s * np.cos(th), s * np.sin(th)
    return np.array([[c, -sn, tx], [sn, c, ty]], np.float64)


def stats(m):
    M = cv2.moments(m, True)
    cx, cy = M["m10"] / M["m00"], M["m01"] / M["m00"]
    th = 0.5 * np.arctan2(2 * M["mu11"], M["mu20"] - M["mu02"])
    return cx, cy, M["m00"], th


def fit(mask, ref_mask):
    H, W = ref_mask.shape
    ref = cv2.GaussianBlur(ref_mask.astype(np.float32), (0, 0), 2)
    m = mask.astype(np.float32)

    def loss(p):
        w = cv2.warpAffine(m, sim(p).astype(np.float32), (W, H), flags=cv2.INTER_LINEAR)
        w = cv2.GaussianBlur(w, (0, 0), 2)
        inter = (w * ref).sum()
        return 1 - inter / ((w + ref - w * ref).sum() + 1e-6)

    cx, cy, A, th = stats(mask)
    rx, ry, RA, rth = stats(ref_mask)
    s = np.sqrt(RA / A)
    cands = []
    for d in (rth - th, rth - th + np.pi):  # 主轴方向有 180° 歧义，两个都试
        c, sn = s * np.cos(d), s * np.sin(d)
        cands.append(np.array([s, d, rx - (c * cx - sn * cy), ry - (sn * cx + c * cy)]))
    p0 = min(cands, key=loss)
    r = minimize(loss, p0, method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-7, "maxiter": 3000})
    return r.x, 1 - r.fun


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="原始透明 PNG 所在文件夹")
    ap.add_argument("--out", required=True, help="输出文件夹")
    ap.add_argument("--order", nargs="+", required=True, help="按顺序列出文件名（不含 .png）")
    ap.add_argument("--names", nargs="+", help="输出文件名（与 --order 一一对应），默认同名")
    ap.add_argument("--ref", required=True, help="作为对齐基准的那张（不含 .png）")
    ap.add_argument("--height", type=int, default=1800, help="输出图片高度（像素）")
    ap.add_argument("--format", default="webp", choices=["webp", "png"])
    ap.add_argument("--frame", help="沿用已有的 frame.json（保证新图与旧图同一画面）")
    ap.add_argument("--margin", type=float, default=0.04)
    a = ap.parse_args()
    names = a.names or a.order
    assert len(names) == len(a.order), "--names 数量必须和 --order 一致"
    os.makedirs(a.out, exist_ok=True)

    ref_full = load_rgba(os.path.join(a.src, a.ref + ".png"))
    FH, FW = ref_full.shape[:2]
    ref_small = cv2.resize(ref_full[:, :, 3], None, fx=WORK, fy=WORK, interpolation=cv2.INTER_AREA)
    ref_mask = body_mask(ref_small)
    del ref_full

    params = {}
    for key in a.order:
        im = load_rgba(os.path.join(a.src, key + ".png"))
        if im.shape[:2] != (FH, FW):
            sys.exit(f"{key}.png 尺寸 {im.shape[1]}x{im.shape[0]} 与基准 {FW}x{FH} 不同，请导出同尺寸画布")
        sm = cv2.resize(im[:, :, 3], None, fx=WORK, fy=WORK, interpolation=cv2.INTER_AREA)
        p, iou = fit(body_mask(sm), ref_mask)
        params[key] = p
        print(f"  {key:>6}: 轮廓重合度 IoU={iou:.3f}  缩放={p[0]:.3f}  旋转={(np.degrees(p[1]) + 180) % 360 - 180:+.2f}°")

    # 画面范围
    if a.frame and os.path.exists(a.frame):
        fr = json.load(open(a.frame))
        x0, y0, x1, y1 = fr["crop"]
        out_scale = fr["scale"]
        print("沿用画面:", a.frame)
    else:
        H, W = ref_mask.shape
        union = np.zeros((H, W), np.uint8)
        for key in a.order:
            im = cv2.imread(os.path.join(a.src, key + ".png"), cv2.IMREAD_UNCHANGED)
            sm = cv2.resize(im[:, :, 3], None, fx=WORK, fy=WORK, interpolation=cv2.INTER_AREA)
            union |= (cv2.warpAffine(sm, sim(params[key]).astype(np.float32), (W, H)) > 8).astype(np.uint8)
        ys, xs = np.nonzero(union)
        x0, x1, y0, y1 = xs.min() / WORK, (xs.max() + 1) / WORK, ys.min() / WORK, (ys.max() + 1) / WORK
        mg = a.margin * max(x1 - x0, y1 - y0)
        x0, y0 = max(0, x0 - mg), max(0, y0 - mg)
        x1, y1 = min(FW, x1 + mg), min(FH, y1 + mg)
        out_scale = a.height / (y1 - y0)
        fr = {"ref": a.ref, "crop": [x0, y0, x1, y1], "scale": out_scale,
              "size": [int(round((x1 - x0) * out_scale)), int(round((y1 - y0) * out_scale))]}
        json.dump(fr, open(os.path.join(a.out, "frame.json"), "w"), indent=2)
    OW, OH = int(round((x1 - x0) * out_scale)), int(round((y1 - y0) * out_scale))
    print(f"输出尺寸 {OW}x{OH}")

    for key, outname in zip(a.order, names):
        im = load_rgba(os.path.join(a.src, key + ".png"))
        p = params[key]
        # 小图参数 -> 原图坐标
        Mf = sim(p)
        Mf[:, 2] /= WORK
        # 原图 -> 输出画面
        T = np.array([[out_scale, 0, -x0 * out_scale], [0, out_scale, -y0 * out_scale], [0, 0, 1]])
        M = T @ np.vstack([Mf, [0, 0, 1]])
        f = out_scale * p[0]  # 总缩放：先用 INTER_AREA 缩小，避免锯齿
        # 预乘 alpha，避免边缘发黑
        rgba = im.astype(np.float32)
        rgba[:, :, :3] *= rgba[:, :, 3:4] / 255.0
        pre = cv2.resize(rgba, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        R = M @ np.diag([1 / f, 1 / f, 1])
        w = cv2.warpAffine(pre, R[:2].astype(np.float32), (OW, OH), flags=cv2.INTER_CUBIC,
                           borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        al = np.clip(w[:, :, 3:4], 0, 255)
        rgb = np.where(al > 0.5, w[:, :, :3] * 255.0 / np.maximum(al, 1e-3), 0)
        outim = np.dstack([np.clip(rgb, 0, 255), al]).astype(np.uint8)
        path = os.path.join(a.out, f"{outname}.{a.format}")
        if a.format == "webp":
            cv2.imwrite(path, outim, [cv2.IMWRITE_WEBP_QUALITY, 92])
        else:
            cv2.imwrite(path, outim)
        print(f"  -> {path}  ({os.path.getsize(path)//1024} KB)")


if __name__ == "__main__":
    main()
