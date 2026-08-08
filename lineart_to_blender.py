#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把 PNG 线稿转换成 Blender 3D 文件（.blend）。

效果：线稿的黑色线条会变成 3D 的细管，线条上布满一圈小圆球（点），
类似 Blender 编辑模式下"顶点把线条包裹起来"的效果。

支持两种线稿：
  - 透明底（线条有透明度信息，背景完全透明）
  - 白底（背景为白色，线条为深色）

依赖：Python 3.9+、Pillow、numpy，以及电脑上安装的 Blender 3.0+。

用法示例：
  python lineart_to_blender.py 线稿.png
  python lineart_to_blender.py 线稿.png -o 输出.blend --background auto
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import subprocess
import tempfile
import uuid
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError:
    raise SystemExit("缺少依赖库，请先运行：pip install -r requirements.txt")

def _script_dir() -> Path:
    """找到脚本所在目录；打包成 exe 后返回 PyInstaller 解压目录。"""
    if getattr(sys, "frozen", False):
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            return Path(bundle)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


SCRIPT_DIR = _script_dir()
BUILDER_SCRIPT = SCRIPT_DIR / "blender_builder.py"

BLENDER_COMMON_DIRS = [
    Path(r"C:\Program Files\Blender Foundation"),
    Path(r"C:\Program Files (x86)\Blender Foundation"),
    Path(r"D:\Blender Foundation"),
    Path(r"D:\Program Files\Blender Foundation"),
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Blender Foundation",
    Path(r"D:\Software\DesignSoftware\Blender Foundation"),
]


# ---------------------------------------------------------------------------
# 图片处理
# ---------------------------------------------------------------------------

def has_alpha_channel(img) -> bool:
    """判断图片是否自带透明度信息。"""
    return img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info


def detect_background(rgba: np.ndarray, alpha_known: bool) -> str:
    """自动判断线稿背景：透明底还是白底。"""
    if alpha_known:
        alpha = rgba[..., 3]
        if float(np.mean(alpha <= 8)) > 0.02:
            return "transparent"
    corners = np.concatenate(
        [
            rgba[:8, :8].reshape(-1, 4),
            rgba[:8, -8:].reshape(-1, 4),
            rgba[-8:, :8].reshape(-1, 4),
            rgba[-8:, -8:].reshape(-1, 4),
        ]
    )
    luminance = 0.299 * corners[:, 0] + 0.587 * corners[:, 1] + 0.114 * corners[:, 2]
    return "white" if float(np.mean(luminance)) > 200.0 else "transparent"


def maybe_downscale(img: Image.Image, max_size: int):
    """图片太大时先缩小，避免处理太慢。"""
    longest = max(img.size)
    if longest <= max_size:
        return img, 1.0
    factor = max_size / longest
    new_size = (max(1, round(img.width * factor)), max(1, round(img.height * factor)))
    resample = getattr(Image, "Resampling", Image)
    return img.resize(new_size, resample.LANCZOS), factor


def build_mask(rgba: np.ndarray, background: str, threshold: float) -> np.ndarray:
    """根据背景类型，找出"线条"所在的像素。"""
    if background == "transparent":
        return rgba[..., 3] > threshold * 255
    luminance = 0.299 * rgba[..., 0] + 0.587 * rgba[..., 1] + 0.114 * rgba[..., 2]
    return luminance < threshold * 255


def remove_isolated_pixels(mask: np.ndarray) -> np.ndarray:
    """去掉完全孤立的小杂点。"""
    m = mask.astype(np.uint8)
    padded = np.pad(m, 1, mode="constant")
    h, w = m.shape
    neighbor_count = (
        padded[0:h, 0:w]
        + padded[0:h, 1:w + 1]
        + padded[0:h, 2:w + 2]
        + padded[1:h + 1, 0:w]
        + padded[1:h + 1, 2:w + 2]
        + padded[2:h + 2, 0:w]
        + padded[2:h + 2, 1:w + 1]
        + padded[2:h + 2, 2:w + 2]
    )
    return mask & (neighbor_count >= 1)
def thinning_step(img: np.ndarray, sub_step: int) -> np.ndarray:
    """Zhang-Suen 细化算法中的一步。"""
    padded = np.pad(img, 1, mode="constant")
    h, w = img.shape
    p2 = padded[0:h, 1:w + 1]
    p3 = padded[0:h, 2:w + 2]
    p4 = padded[1:h + 1, 2:w + 2]
    p5 = padded[2:h + 2, 2:w + 2]
    p6 = padded[2:h + 2, 1:w + 1]
    p7 = padded[2:h + 2, 0:w]
    p8 = padded[1:h + 1, 0:w]
    p9 = padded[0:h, 0:w]

    sequence = np.stack([p2, p3, p4, p5, p6, p7, p8, p9, p2])
    transitions = np.count_nonzero(np.diff(sequence.astype(np.int16), axis=0) == 1, axis=0)
    neighbor_sum = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9

    condition = (img == 1) & (neighbor_sum >= 2) & (neighbor_sum <= 6) & (transitions == 1)
    if sub_step == 1:
        condition &= (p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)
    else:
        condition &= (p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0)

    result = img.copy()
    result[condition] = 0
    return result


def zhang_suen(mask: np.ndarray, max_iterations: int = 3000) -> np.ndarray:
    """把粗线条细化成 1 像素宽的中心线。"""
    img = mask.astype(np.uint8)
    for _ in range(max_iterations):
        changed = False
        step1 = thinning_step(img, 1)
        if not np.array_equal(img, step1):
            changed = True
            img = step1
        step2 = thinning_step(img, 2)
        if not np.array_equal(img, step2):
            changed = True
            img = step2
        if not changed:
            break
    return img.astype(bool)


def trace_skeleton(skeleton: np.ndarray):
    """把骨架像素连成一条条线，返回（路径列表, 纵坐标, 横坐标）。"""
    ys, xs = np.nonzero(skeleton)
    count = len(ys)
    if count == 0:
        return [], ys, xs

    index = {}
    for i in range(count):
        index[(int(ys[i]), int(xs[i]))] = i

    offsets = [
        (dy, dx)
        for dy in (-1, 0, 1)
        for dx in (-1, 0, 1)
        if not (dy == 0 and dx == 0)
    ]
    adjacent = [[] for _ in range(count)]
    for (y, x), i in index.items():
        for dy, dx in offsets:
            j = index.get((y + dy, x + dx))
            if j is not None:
                adjacent[i].append(j)

    degree = [len(neighbors) for neighbors in adjacent]
    visited = [False] * count

    def walk(start: int, previous: int = -1):
        path = [start]
        cur = start
        visited[cur] = True
        while True:
            next_pixel = None
            for j in adjacent[cur]:
                if j != previous and not visited[j]:
                    next_pixel = j
                    break
            if next_pixel is None:
                break
            if degree[next_pixel] != 2:
                path.append(next_pixel)
                if degree[next_pixel] < 3:
                    visited[next_pixel] = True
                break
            previous, cur = cur, next_pixel
            path.append(cur)
            visited[cur] = True
        return path

    paths = []
    # 从端点出发
    for i in range(count):
        if degree[i] == 1 and not visited[i]:
            paths.append(walk(i))
    # 从分叉点出发，走还没有走过的分支
    for i in range(count):
        if degree[i] >= 3:
            for j in adjacent[i]:
                if degree[j] == 2 and not visited[j]:
                    paths.append(walk(j, previous=i))
    # 剩下的封闭环
    for i in range(count):
        if degree[i] == 2 and not visited[i]:
            paths.append(walk(i))
    # 完全孤立的点
    for i in range(count):
        if degree[i] == 0 and not visited[i]:
            paths.append([i])
    return paths, ys, xs


def sample_paths(paths, spacing: int, ys: np.ndarray, xs: np.ndarray):
    """把每条线按间距采样成点，并记录点与点之间的连接。"""
    vertices = []
    edges = []
    for path in paths:
        if len(path) == 1:
            vertices.append((int(ys[path[0]]), int(xs[path[0]])))
            continue
        sampled = [path[0]]
        last = 0
        for i in range(1, len(path)):
            if i - last >= spacing:
                sampled.append(path[i])
                last = i
        if sampled[-1] != path[-1]:
            sampled.append(path[-1])
        for i, pixel_index in enumerate(sampled):
            global_index = len(vertices)
            vertices.append((int(ys[pixel_index]), int(xs[pixel_index])))
            if i > 0:
                edges.append((global_index - 1, global_index))
    return vertices, edges


def trace_pixel_boundaries(mask: np.ndarray):
    """像素级边界追踪（crack tracing），返回蒙版边界的闭合多边形（y, x 坐标）。

    逐像素描边，轮廓与蒙版拓扑严格一致；细线条、斜线、多处交叉的复杂线稿
    不会像 marching squares 那样出现轮廓断裂和错误跨接。
    """
    mask = mask.astype(np.uint8)
    h, w = mask.shape
    padded = np.zeros((h + 2, w + 2), dtype=np.uint8)
    padded[1:-1, 1:-1] = mask
    hp, wp = padded.shape

    # 收集所有“实体像素/背景像素”之间的边界边，每条边记录它邻接的实体像素
    edges = []
    for gy in range(1, hp):
        for gx in range(wp - 1):
            if padded[gy - 1, gx] != padded[gy, gx]:
                filled = (gy - 1, gx) if padded[gy - 1, gx] else (gy, gx)
                edges.append((gy, gx, gy, gx + 1, filled[0], filled[1]))
    for gy in range(hp - 1):
        for gx in range(1, wp):
            if padded[gy, gx - 1] != padded[gy, gx]:
                filled = (gy, gx - 1) if padded[gy, gx - 1] else (gy, gx)
                edges.append((gy, gx, gy + 1, gx, filled[0], filled[1]))

    # 每个网格角点邻接的边；四边角点（斜对角相接）按所属实体像素配对
    corner_edges = {}
    for idx, edge in enumerate(edges):
        for corner in ((edge[0], edge[1]), (edge[2], edge[3])):
            corner_edges.setdefault(corner, []).append(idx)

    pairs = {}
    for corner, ids in corner_edges.items():
        if len(ids) == 2:
            a, b = ids
            pairs[(corner, a)] = b
            pairs[(corner, b)] = a
        elif len(ids) == 4:
            groups = {}
            for i in ids:
                groups.setdefault((edges[i][4], edges[i][5]), []).append(i)
            for group in groups.values():
                if len(group) == 2:
                    a, b = group
                    pairs[(corner, a)] = b
                    pairs[(corner, b)] = a

    used = [False] * len(edges)
    loops = []
    for start in range(len(edges)):
        if used[start]:
            continue
        start_corner = (edges[start][0], edges[start][1])
        current = start
        current_corner = start_corner
        used[current] = True
        points = [start_corner]
        while True:
            nxt = pairs.get((current_corner, current))
            if nxt is None or used[nxt]:
                break
            used[nxt] = True
            edge = edges[nxt]
            if (edge[0], edge[1]) == current_corner:
                current_corner = (edge[2], edge[3])
            else:
                current_corner = (edge[0], edge[1])
            points.append(current_corner)
            current = nxt
            if current_corner == start_corner:
                break
        if len(points) >= 3:
            loops.append([(float(y - 1), float(x - 1)) for y, x in points])
    return loops


def remove_collinear_points(loop) -> list:
    """去掉共线的中间点（像素边界会产生大量台阶点，去掉后只留拐角）。"""
    points = []
    n = len(loop)
    for i in range(n):
        p0 = loop[(i - 1) % n]
        p1 = loop[i]
        p2 = loop[(i + 1) % n]
        cross = (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0])
        if abs(cross) > 1e-9:
            points.append(p1)
    return points


def polygon_area(loop) -> float:
    """鞋带公式计算多边形面积（带正负号）。"""
    area = 0.0
    n = len(loop)
    for i in range(n):
        y1, x1 = loop[i]
        y2, x2 = loop[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return area / 2.0


def simplify_loop(loop, spacing: int):
    """去掉重复点，并按间距抽稀轮廓点。"""
    points = []
    for p in loop:
        if not points or abs(p[0] - points[-1][0]) > 1e-9 or abs(p[1] - points[-1][1]) > 1e-9:
            points.append(p)
    if len(points) < 3:
        return points
    keep = [points[0]]
    last = 0
    for i in range(1, len(points)):
        distance = ((points[i][0] - points[last][0]) ** 2
                    + (points[i][1] - points[last][1]) ** 2) ** 0.5
        if distance >= spacing:
            keep.append(points[i])
            last = i
    if keep[-1] != points[-1]:
        keep.append(points[-1])
    return keep


def draw_contours_debug(rgba: np.ndarray, loops, output_path: Path) -> None:
    """把轮廓画到原图上，方便检查。"""
    image = Image.fromarray(rgba).convert("RGB")
    draw = ImageDraw.Draw(image)
    for loop in loops:
        screen_points = [(round(x), round(y)) for y, x in loop]
        if screen_points:
            draw.line(screen_points + [screen_points[0]], fill=(255, 80, 0), width=2)
    image.save(output_path.with_suffix(".contours.png"))

# ---------------------------------------------------------------------------
# 调用 Blender
# ---------------------------------------------------------------------------

def find_blender(explicit: str | None):
    """查找 Blender 可执行文件。"""
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return str(candidate)
        raise SystemExit(f"找不到 Blender：{explicit}")
    env_path = os.environ.get("BLENDER_EXE")
    if env_path:
        candidate = Path(env_path)
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("blender")
    if found:
        return found
    for root in BLENDER_COMMON_DIRS:
        if root.is_dir():
            for name in ("blender.exe", "blender-launcher.exe"):
                matches = sorted(root.rglob(name))
                if matches:
                    return str(matches[-1])
    return None


def run_blender(blender: str, args, data_path: Path, output_path: Path, log=print) -> None:
    """用后台模式运行 Blender，生成 .blend 文件。"""
    command = [
        blender,
        "--background",
        "--python", str(BUILDER_SCRIPT),
        "--",
        "--data", str(data_path),
        "--output", str(output_path),
        "--world-size", str(args.world_size),
        "--point-size", str(args.point_size),
        "--line-thickness", str(args.line_thickness),
        "--line-color", args.line_color,
        "--point-color", args.point_color,
        "--background-color", args.background_color,
        "--mode", getattr(args, "mode", "solid"),
        "--thickness", str(getattr(args, "thickness", 0.02)),
    ]
    if args.with_image:
        command += ["--image", str(Path(args.input).resolve())]
    if getattr(args, "with_camera", False):
        command += ["--with-camera"]
    if getattr(args, "with_light", False):
        command += ["--with-light"]
    log("正在调用 Blender 生成文件……")
    subprocess.run(command, check=True)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        description="把 PNG 线稿转换成 Blender 3D 文件（实体平面 / 线条加点）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("input", help="输入线稿 PNG 文件")
    parser.add_argument("-o", "--output", help="输出 .blend 文件路径（默认与输入同名）")
    parser.add_argument(
        "--background",
        choices=["auto", "transparent", "white"],
        default="auto",
        help="线稿背景类型：自动识别 / 透明底 / 白底",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.5,
        help="线条判定阈值（0~1）：透明底看透明度，白底看颜色深浅",
    )
    parser.add_argument(
        "--spacing",
        type=int,
        default=4,
        help="线条上每几个像素放一个点（数字越小点越密）",
    )
    parser.add_argument(
        "--max-size",
        type=int,
        default=1800,
        help="图片最长边超过该值时先缩小，防止处理太慢",
    )
    parser.add_argument(
        "--world-size",
        type=float,
        default=2.0,
        help="模型在 Blender 中的大小（米）",
    )
    parser.add_argument(
        "--point-size",
        type=float,
        default=0.006,
        help="点（小球）的半径",
    )
    parser.add_argument(
        "--line-thickness",
        type=float,
        default=0.0015,
        help="黑色线条的粗细",
    )
    parser.add_argument(
        "--mode",
        choices=["solid", "lines"],
        default="solid",
        help="solid：把线条围成的区域变成实体平面（默认）；lines：沿线条布置点",
    )
    parser.add_argument(
        "--thickness",
        type=float,
        default=0.02,
        help="实体模式的厚度（米），0 表示纯平面",
    )
    parser.add_argument(
        "--min-area",
        type=float,
        default=10,
        help="实体模式下忽略面积小于该值（像素）的小噪点",
    )
    parser.add_argument("--line-color", default="000000", help="线条颜色（十六进制）")
    parser.add_argument("--point-color", default="FF8800", help="点的颜色（十六进制）")
    parser.add_argument(
        "--background-color",
        default="1A1A1A",
        help="场景背景颜色（十六进制）",
    )
    parser.add_argument(
        "--blender-path",
        help="Blender 可执行文件路径（不填则自动查找）",
    )
    parser.add_argument(
        "--with-image",
        action="store_true",
        help="在模型后面放一块显示原线稿的平面，方便对照",
    )
    parser.add_argument(
        "--with-camera",
        action="store_true",
        help="在生成的场景里加一台朝向模型的摄像机（默认不加）",
    )
    parser.add_argument(
        "--with-light",
        action="store_true",
        help="在生成的场景里加一盏灯光（默认不加）",
    )
    parser.add_argument(
        "--no-blender",
        action="store_true",
        help="不调用 Blender，只生成中间点数据（用于调试）",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="保留中间图片和点数据，方便检查",
    )
    args = parser.parse_args(argv)

    process_lineart(args)


def avoid_existing(path) -> Path:
    """如果目标文件已存在，自动换一个不冲突的名字，避免覆盖已有文件。"""
    path = Path(path)
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def process_lineart(args, log=print):
    """核心转换流程：图片处理 + 调用 Blender。命令行和图形界面共用。"""
    input_path = Path(args.input)
    if not input_path.is_file():
        raise SystemExit(f"找不到输入文件：{input_path}")

    output_path = Path(args.output) if args.output else input_path.with_suffix(".blend")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not getattr(args, "overwrite", False) and output_path.exists():
        output_path = avoid_existing(output_path)
        log(f"输出文件已存在，自动改名为：{output_path}")

    # 1. 读取图片，判断背景
    log("正在读取图片……")
    image = Image.open(input_path)
    alpha_known = has_alpha_channel(image)
    image = image.convert("RGBA")
    image, _ = maybe_downscale(image, args.max_size)
    rgba = np.asarray(image, dtype=np.uint8)

    background = args.background
    if background == "auto":
        background = detect_background(rgba, alpha_known)
    log(f"背景类型：{background}")

    mask = build_mask(rgba, background, args.threshold)
    mask = remove_isolated_pixels(mask)
    if int(mask.sum()) == 0:
        raise SystemExit("没有检测到线条，请尝试调整 --threshold 或指定 --background")

    # 2. 按模式处理
    if getattr(args, "mode", "solid") == "solid":
        return process_solid(args, mask, rgba, output_path, log)
    return process_lines(args, mask, rgba, output_path, log)


def process_solid(args, mask, rgba, output_path, log):
    """实体平面模式：提取图形轮廓，交给 Blender 填充成带厚度的实体。"""
    log("正在提取图形轮廓……")
    loops = trace_pixel_boundaries(mask)
    simplified = []
    min_area = float(getattr(args, "min_area", 10))
    spacing = max(2, int(getattr(args, "spacing", 4)))
    for loop in loops:
        if abs(polygon_area(loop)) < min_area:
            continue
        points = remove_collinear_points(loop)
        if len(points) < 3:
            continue
        points = simplify_loop(points, spacing)
        if len(points) >= 3:
            simplified.append(points)
    if not simplified:
        raise SystemExit("没有提取到可用的图形轮廓，请尝试调整 --threshold。")
    total_points = sum(len(loop) for loop in simplified)
    log(f"共 {len(simplified)} 个轮廓，{total_points} 个轮廓点")

    data_path = Path(tempfile.gettempdir()) / f"lineart_{uuid.uuid4().hex}.npz"
    np.savez(
        data_path,
        mode=np.array("solid"),
        loops=np.array(simplified, dtype=object),
        width=int(rgba.shape[1]),
        height=int(rgba.shape[0]),
        allow_pickle=True,
    )

    if args.debug:
        Image.fromarray((mask * 255).astype(np.uint8)).save(
            output_path.with_suffix(".mask.png")
        )
        draw_contours_debug(rgba, simplified, output_path)
        keep_path = output_path.with_suffix(".contours.npz")
        shutil.copyfile(data_path, keep_path)
        log("已保留中间文件：" + str(keep_path))

    try:
        if args.no_blender:
            log("已生成轮廓数据（未调用 Blender）：" + str(data_path))
            return output_path
        blender = find_blender(args.blender_path)
        if blender is None:
            raise SystemExit(
                "没有找到 Blender。请先安装 Blender，再用 --blender-path 指定它的位置；\n"
                "也可以先用 --no-blender 生成中间数据，再手动运行 Blender 脚本。"
            )
        run_blender(blender, args, data_path, output_path, log)
        log("完成！3D 文件已保存：" + str(output_path))
        return output_path
    finally:
        if not args.debug:
            try:
                data_path.unlink()
            except OSError:
                pass


def process_lines(args, mask, rgba, output_path, log):
    """线条加点模式：沿线条中心线布置点（保留原功能）。"""
    log("正在提取线条中心线……")
    skeleton = zhang_suen(mask)
    if not skeleton.any():
        raise SystemExit("线条提取失败，请尝试调整 --threshold")

    log("正在在线条上布置点……")
    paths, ys, xs = trace_skeleton(skeleton)
    points, edges = sample_paths(paths, max(1, args.spacing), ys, xs)
    if not points:
        raise SystemExit("没有提取到可用于建模的线条。")
    log(f"共 {len(points)} 个点，{len(edges)} 段线条")

    data_path = Path(tempfile.gettempdir()) / f"lineart_{uuid.uuid4().hex}.npz"
    np.savez(
        data_path,
        mode=np.array("lines"),
        points=np.asarray(points, dtype=np.int64),
        edges=np.asarray(edges, dtype=np.int64),
        width=int(rgba.shape[1]),
        height=int(rgba.shape[0]),
    )

    if args.debug:
        Image.fromarray((mask * 255).astype(np.uint8)).save(
            output_path.with_suffix(".mask.png")
        )
        Image.fromarray((skeleton * 255).astype(np.uint8)).save(
            output_path.with_suffix(".skeleton.png")
        )
        keep_path = output_path.with_suffix(".points.npz")
        shutil.copyfile(data_path, keep_path)
        log("已保留中间文件：" + str(keep_path))

    try:
        if args.no_blender:
            log("已生成中间点数据（未调用 Blender）：" + str(data_path))
            return output_path
        blender = find_blender(args.blender_path)
        if blender is None:
            raise SystemExit(
                "没有找到 Blender。请先安装 Blender，再用 --blender-path 指定它的位置；\n"
                "也可以先用 --no-blender 生成中间数据，再手动运行 Blender 脚本。"
            )
        run_blender(blender, args, data_path, output_path, log)
        log("完成！3D 文件已保存：" + str(output_path))
        return output_path
    finally:
        if not args.debug:
            try:
                data_path.unlink()
            except OSError:
                pass

if __name__ == "__main__":
    main()
