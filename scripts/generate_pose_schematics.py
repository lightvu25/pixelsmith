#!/usr/bin/env python3
"""Generate 8 deterministic MIT owner-original pixel-art pose/depth/detail/VFX schematic PNGs (VR-001..VR-008)."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np
from PIL import Image

RGBA = Tuple[int, int, int, int]

# Shared deterministic schematic palette
BG_DARK: RGBA = (20, 24, 34, 255)
PANEL_BG: RGBA = (28, 34, 48, 255)
PANEL_BORDER: RGBA = (62, 74, 102, 255)
GRID_LINE: RGBA = (42, 50, 68, 255)
TEXT_MAIN: RGBA = (236, 242, 252, 255)
TEXT_MUTED: RGBA = (156, 170, 196, 255)
ACCENT_GOLD: RGBA = (248, 200, 86, 255)
ACCENT_CYAN: RGBA = (92, 214, 244, 255)
ACCENT_CORAL: RGBA = (244, 114, 104, 255)
ACCENT_MINT: RGBA = (116, 224, 160, 255)

# Limb / volume colors (near vs receding)
SIL_NEAR_HI: RGBA = (164, 228, 250, 255)
SIL_NEAR_MID: RGBA = (92, 174, 218, 255)
SIL_NEAR_SHAD: RGBA = (56, 112, 162, 255)
SIL_FAR_DARK: RGBA = (42, 68, 102, 255)
SIL_OUTLINE: RGBA = (12, 16, 24, 255)
DUST_LIGHT: RGBA = (212, 220, 236, 255)
DUST_MID: RGBA = (138, 152, 178, 255)

# Compact deterministic 3x5 pixel bitmap font (uppercase + digits + punctuation)
_FONT_3X5: Dict[str, Tuple[str, ...]] = {
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
    "C": ("011", "100", "100", "100", "011"),
    "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"),
    "F": ("111", "100", "110", "100", "100"),
    "G": ("011", "100", "101", "101", "011"),
    "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"),
    "J": ("001", "001", "001", "101", "010"),
    "K": ("101", "101", "110", "101", "101"),
    "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "111", "101", "101"),
    "N": ("110", "101", "101", "101", "101"),
    "O": ("010", "101", "101", "101", "010"),
    "P": ("110", "101", "110", "100", "100"),
    "Q": ("010", "101", "101", "011", "001"),
    "R": ("110", "101", "110", "101", "101"),
    "S": ("011", "100", "010", "001", "110"),
    "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"),
    "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "111", "111", "101"),
    "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"),
    "Z": ("111", "001", "010", "100", "111"),
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("110", "001", "010", "100", "111"),
    "3": ("110", "001", "010", "001", "110"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "110", "001", "110"),
    "6": ("011", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "110"),
    ":": ("000", "010", "000", "010", "000"),
    "-": ("000", "000", "111", "000", "000"),
    "+": ("000", "010", "111", "010", "000"),
    "/": ("001", "001", "010", "100", "100"),
    ".": ("000", "000", "000", "000", "010"),
    ",": ("000", "000", "000", "010", "100"),
    "(": ("010", "100", "100", "100", "010"),
    ")": ("010", "001", "001", "001", "010"),
    "=": ("000", "111", "000", "111", "000"),
    "<": ("001", "010", "100", "010", "001"),
    ">": ("100", "010", "001", "010", "100"),
    "|": ("010", "010", "010", "010", "010"),
    "*": ("101", "010", "111", "010", "101"),
    "%": ("101", "001", "010", "100", "101"),
    "~": ("000", "010", "101", "000", "000"),
    " ": ("000", "000", "000", "000", "000"),
}


def make_canvas(w: int = 480, h: int = 270) -> np.ndarray:
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[:, :] = BG_DARK
    return arr


def fill_rect(arr: np.ndarray, x: int, y: int, w: int, h: int, color: RGBA) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(arr.shape[1], x + w), min(arr.shape[0], y + h)
    if x1 > x0 and y1 > y0:
        arr[y0:y1, x0:x1] = color


def draw_rect_border(arr: np.ndarray, x: int, y: int, w: int, h: int, color: RGBA) -> None:
    fill_rect(arr, x, y, w, 1, color)
    fill_rect(arr, x, y + h - 1, w, 1, color)
    fill_rect(arr, x, y, 1, h, color)
    fill_rect(arr, x + w - 1, y, 1, h, color)


def draw_panel(arr: np.ndarray, x: int, y: int, w: int, h: int, bg: RGBA = PANEL_BG, border: RGBA = PANEL_BORDER) -> None:
    fill_rect(arr, x, y, w, h, bg)
    draw_rect_border(arr, x, y, w, h, border)


def draw_line(arr: np.ndarray, x0: int, y0: int, x1: int, y1: int, color: RGBA, thickness: int = 1, dash: int = 0) -> None:
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    step = 0
    r = max(0, thickness // 2)
    while True:
        if dash <= 0 or (step // dash) % 2 == 0:
            fill_rect(arr, x0 - r, y0 - r, thickness, thickness, color)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        step += 1


def draw_ellipse(arr: np.ndarray, cx: int, cy: int, rx: int, ry: int, color: RGBA) -> None:
    if rx <= 0 or ry <= 0:
        return
    yy, xx = np.ogrid[: arr.shape[0], : arr.shape[1]]
    mask = ((xx - cx) / float(rx)) ** 2 + ((yy - cy) / float(ry)) ** 2 <= 1.0
    arr[mask] = color


def draw_polygon(arr: np.ndarray, pts: Sequence[Tuple[int, int]], color: RGBA) -> None:
    if len(pts) < 3:
        return
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1 = max(0, min(xs)), min(arr.shape[1] - 1, max(xs))
    y0, y1 = max(0, min(ys)), min(arr.shape[0] - 1, max(ys))
    n = len(pts)
    for y in range(y0, y1 + 1):
        nodes: List[float] = []
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if (yi < y <= yj) or (yj < y <= yi):
                nodes.append(xi + (y - yi) / float(yj - yi) * (xj - xi))
            j = i
        nodes.sort()
        for k in range(0, len(nodes) - 1, 2):
            sx0 = max(x0, int(round(nodes[k])))
            sx1 = min(x1, int(round(nodes[k + 1])))
            if sx1 >= sx0:
                arr[y, sx0 : sx1 + 1] = color


def draw_text(arr: np.ndarray, x: int, y: int, text: str, color: RGBA = TEXT_MAIN, scale: int = 2) -> None:
    cx = x
    for ch in text.upper():
        glyph = _FONT_3X5.get(ch, _FONT_3X5[" "])
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "1":
                    fill_rect(arr, cx + rx * scale, y + ry * scale, scale, scale, color)
        cx += 4 * scale


def draw_runner(
    arr: np.ndarray,
    cx: int,
    ground_y: int,
    head_dy: int,
    torso_lean: int,
    near_knee: Tuple[int, int],
    near_foot: Tuple[int, int],
    far_knee: Tuple[int, int],
    far_foot: Tuple[int, int],
    near_hand: Tuple[int, int],
    far_hand: Tuple[int, int],
) -> None:
    """Draw a crisp bipedal silhouette with near/far limb value separation."""
    hip_x, hip_y = cx, ground_y - 22 + head_dy
    sh_x, sh_y = cx + torso_lean, hip_y - 18
    head_x, head_y = sh_x + 2, sh_y - 10

    # Far arm & far leg (darkened ~35% for depth separation)
    draw_line(arr, sh_x, sh_y + 2, sh_x + far_hand[0], sh_y + far_hand[1], SIL_FAR_DARK, thickness=4)
    draw_line(arr, hip_x, hip_y, hip_x + far_knee[0], hip_y + far_knee[1], SIL_FAR_DARK, thickness=5)
    draw_line(arr, hip_x + far_knee[0], hip_y + far_knee[1], hip_x + far_foot[0], hip_y + far_foot[1], SIL_FAR_DARK, thickness=4)

    # Torso & head
    draw_line(arr, hip_x, hip_y, sh_x, sh_y, SIL_NEAR_SHAD, thickness=10)
    draw_line(arr, hip_x + 1, hip_y - 1, sh_x + 1, sh_y + 1, SIL_NEAR_MID, thickness=6)
    draw_ellipse(arr, head_x, head_y, 7, 7, SIL_NEAR_MID)
    draw_ellipse(arr, head_x + 1, head_y - 1, 5, 5, SIL_NEAR_HI)
    # Visor eye cue showing facing right
    fill_rect(arr, head_x + 2, head_y - 2, 4, 2, ACCENT_GOLD)

    # Near leg & near arm (brighter, higher contrast)
    draw_line(arr, hip_x, hip_y, hip_x + near_knee[0], hip_y + near_knee[1], SIL_NEAR_MID, thickness=5)
    draw_line(arr, hip_x + near_knee[0], hip_y + near_knee[1], hip_x + near_foot[0], hip_y + near_foot[1], SIL_NEAR_HI, thickness=4)
    draw_line(arr, sh_x, sh_y + 2, sh_x + near_hand[0], sh_y + near_hand[1], SIL_NEAR_HI, thickness=4)


def render_vr001(out_path: Path) -> None:
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 10, "VR-001: 8/6/4 RUN + TORSO YAW + HEAD BOB", ACCENT_GOLD, scale=2)
    draw_text(arr, 12, 24, "8F SMOOTH | 6F PUNCHY | 4F SNAPPY (DROP PASSING)", TEXT_MUTED, scale=1)

    # Top panel: 4 key phases with head-bob guide lines
    draw_panel(arr, 12, 36, 456, 146)
    ground_y = 160
    draw_line(arr, 22, ground_y, 458, ground_y, PANEL_BORDER, thickness=1)

    # Head-bob level guides aligned to runner crown height
    y_high, y_neutral, y_down = 100, 106, 112
    draw_line(arr, 24, y_high, 370, y_high, ACCENT_MINT, thickness=1, dash=4)
    draw_line(arr, 24, y_neutral, 370, y_neutral, GRID_LINE, thickness=1, dash=3)
    draw_line(arr, 24, y_down, 370, y_down, ACCENT_CORAL, thickness=1, dash=4)
    draw_text(arr, 376, y_high - 3, "HIGH +2PX", ACCENT_MINT, scale=1)
    draw_text(arr, 376, y_neutral - 2, "NEUTRAL", TEXT_MUTED, scale=1)
    draw_text(arr, 376, y_down - 1, "DOWN -2PX", ACCENT_CORAL, scale=1)

    poses = [
        ("F0 CONTACT", 68, 0, 5, (8, 10), (14, 21), (-8, 11), (-16, 20), (-12, 6), (12, 4), ACCENT_CYAN),
        ("F1 RECOIL", 150, 6, 6, (6, 9), (4, 17), (-8, 9), (-14, 16), (-10, 8), (11, 6), ACCENT_CORAL),
        ("F2 PASS (DROP 4F)", 238, 1, 5, (3, 11), (0, 20), (-2, 8), (6, 17), (4, 10), (-4, 8), ACCENT_GOLD),
        ("F3 HIGH FLIGHT", 328, -6, 6, (10, 8), (16, 15), (-10, 10), (-19, 14), (-13, 3), (14, 1), ACCENT_MINT),
    ]
    for label, cx, hdy, lean, nk, nf, fk, ff, nh, fh, col in poses:
        draw_runner(arr, cx, ground_y, hdy, lean, nk, nf, fk, ff, nh, fh)
        draw_text(arr, cx - len(label) * 2, 46, label, col, scale=1)

    draw_text(arr, 22, 168, "RULE: TORSO BOUNCES FIRST | DARKEN FAR LIMB ~30% FOR DEPTH", TEXT_MAIN, scale=1)

    # Bottom panel: 3D (X,Y,Z) Torso Yaw Landmark Shifting
    draw_panel(arr, 12, 190, 456, 68)
    draw_text(arr, 22, 198, "3D (X,Y,Z) TORSO YAW LANDMARK SHIFTING:", ACCENT_CYAN, scale=1)
    yaw_cases = [
        ("YAW LEFT (-Z/+X)", 92, -6),
        ("FRONT NEUTRAL", 232, 0),
        ("YAW RIGHT (+Z/-X)", 372, 6),
    ]
    for lbl, tx, shift in yaw_cases:
        fill_rect(arr, tx - 14, 214, 28, 28, SIL_NEAR_SHAD)
        fill_rect(arr, tx - 12, 216, 24, 24, SIL_NEAR_MID)
        # Centerline / sternum / belt buckle shift laterally across torso
        draw_line(arr, tx + shift, 216, tx + shift, 239, ACCENT_GOLD, thickness=2)
        fill_rect(arr, tx + shift - 2, 234, 5, 4, ACCENT_CORAL)
        draw_text(arr, tx - len(lbl) * 2, 246, lbl, TEXT_MUTED, scale=1)

    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr002(out_path: Path) -> None:
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 10, "VR-002: 5-PHASE JUMP ARC + SQUASH/STRETCH", ACCENT_GOLD, scale=2)
    draw_text(arr, 12, 24, "TAKEOFF -> RISE -> APEX INVERT -> FALL -> CONTACT SQUASH", TEXT_MUTED, scale=1)

    draw_panel(arr, 12, 36, 456, 192)
    ground_y = 204
    draw_line(arr, 24, ground_y, 456, ground_y, PANEL_BORDER, thickness=2)

    # Parabolic jump arc
    arc_pts = [(62 + i * 18, int(round(174 - 92 * (1.0 - ((i - 10) / 10.0) ** 2)))) for i in range(21)]
    for i in range(len(arc_pts) - 1):
        if i % 2 == 0:
            draw_line(arr, arc_pts[i][0], arc_pts[i][1], arc_pts[i + 1][0], arc_pts[i + 1][1], ACCENT_CYAN, thickness=1)

    # 1. Takeoff squash + launch dust
    draw_ellipse(arr, 46, ground_y - 3, 7, 4, DUST_MID)
    draw_ellipse(arr, 78, ground_y - 3, 7, 4, DUST_MID)
    draw_ellipse(arr, 62, ground_y - 11, 14, 10, SIL_NEAR_MID)
    draw_ellipse(arr, 62, ground_y - 23, 8, 6, SIL_NEAR_HI)
    draw_text(arr, 34, 212, "1.TAKEOFF", ACCENT_CORAL, scale=1)
    draw_text(arr, 34, 220, "SQUASH+DUST", TEXT_MUTED, scale=1)

    # 2. Rise stretch
    draw_ellipse(arr, 142, 126, 7, 16, SIL_NEAR_MID)
    draw_ellipse(arr, 143, 105, 6, 7, SIL_NEAR_HI)
    draw_line(arr, 138, 138, 132, 152, SIL_FAR_DARK, thickness=4)
    draw_line(arr, 145, 138, 146, 154, SIL_NEAR_HI, thickness=4)
    draw_text(arr, 124, 68, "2.RISE", ACCENT_MINT, scale=1)
    draw_text(arr, 120, 76, "STRETCH", TEXT_MUTED, scale=1)

    # 3. Apex invert (compact tuck + cloth/limb flip)
    draw_ellipse(arr, 240, 82, 11, 10, SIL_NEAR_MID)
    draw_ellipse(arr, 242, 70, 7, 6, SIL_NEAR_HI)
    draw_line(arr, 232, 82, 218, 76, ACCENT_GOLD, thickness=3)  # scarf/trail flipping at apex
    draw_text(arr, 212, 46, "3.APEX INVERT", ACCENT_GOLD, scale=1)
    draw_text(arr, 212, 54, "HANG + FLIP", TEXT_MUTED, scale=1)

    # 4. Fall stretch
    draw_ellipse(arr, 338, 126, 7, 16, SIL_NEAR_MID)
    draw_ellipse(arr, 338, 106, 6, 7, SIL_NEAR_HI)
    draw_line(arr, 334, 118, 326, 100, ACCENT_GOLD, thickness=3)  # trailing scarf upward
    draw_line(arr, 336, 140, 334, 156, SIL_NEAR_HI, thickness=4)
    draw_text(arr, 320, 68, "4.FALL", ACCENT_CYAN, scale=1)
    draw_text(arr, 314, 76, "REACH DOWN", TEXT_MUTED, scale=1)

    # 5. Contact squash + impact dust
    draw_ellipse(arr, 398, ground_y - 4, 9, 4, DUST_LIGHT)
    draw_ellipse(arr, 438, ground_y - 4, 9, 4, DUST_LIGHT)
    draw_ellipse(arr, 418, ground_y - 9, 16, 8, SIL_NEAR_MID)
    draw_ellipse(arr, 418, ground_y - 20, 8, 6, SIL_NEAR_HI)
    draw_text(arr, 384, 212, "5.CONTACT", ACCENT_CORAL, scale=1)
    draw_text(arr, 382, 220, "SQUASH+BRAKE", TEXT_MUTED, scale=1)

    draw_panel(arr, 12, 234, 456, 24)
    draw_text(arr, 22, 243, "VOLUME CONSERVATION: W*H = CONST | EXTREME FRAMES HOLD ~1.4-1.8X", TEXT_MAIN, scale=1)
    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr003(out_path: Path) -> None:
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 10, "VR-003: HERO (1F) VS ENEMY (3-4F) + SLASH SMEAR", ACCENT_GOLD, scale=2)
    draw_text(arr, 12, 24, "PLAYER INPUT SNAPPINESS VS READABLE ENEMY TELEGRAPH", TEXT_MUTED, scale=1)

    # Left panel: Hero 1f anticipation + crescent slash smear
    draw_panel(arr, 12, 36, 222, 222)
    draw_text(arr, 22, 46, "HERO ATTACK: 1F ANTICIPATION", ACCENT_CYAN, scale=1)
    # Timeline strip
    fill_rect(arr, 22, 60, 28, 12, ACCENT_GOLD)
    fill_rect(arr, 52, 60, 44, 12, ACCENT_CORAL)
    fill_rect(arr, 98, 60, 56, 12, ACCENT_MINT)
    draw_text(arr, 25, 63, "1F", SIL_OUTLINE, scale=1)
    draw_text(arr, 56, 63, "STRIKE", SIL_OUTLINE, scale=1)
    draw_text(arr, 104, 63, "FOLLOW", SIL_OUTLINE, scale=1)

    # Hero strike pose + crescent smear arc
    draw_ellipse(arr, 92, 152, 12, 16, SIL_NEAR_MID)
    draw_ellipse(arr, 98, 128, 8, 8, SIL_NEAR_HI)
    draw_line(arr, 90, 166, 74, 198, SIL_FAR_DARK, thickness=5)
    draw_line(arr, 98, 166, 114, 198, SIL_NEAR_HI, thickness=5)
    draw_line(arr, 100, 146, 136, 142, SIL_NEAR_HI, thickness=5)
    # Crescent slash smear arc (outer bright leading edge, inner faded trail)
    for deg in range(-75, 65, 3):
        rad = np.deg2rad(deg)
        ox = int(round(124 + 68 * np.cos(rad)))
        oy = int(round(150 + 54 * np.sin(rad)))
        ix = int(round(118 + 52 * np.cos(rad)))
        iy = int(round(150 + 40 * np.sin(rad)))
        draw_line(arr, ix, iy, ox, oy, SIL_NEAR_MID, thickness=3)
        fill_rect(arr, ox - 1, oy - 1, 3, 3, TEXT_MAIN)
    draw_text(arr, 22, 224, "1F WINDUP -> WIDE CRESCENT SMEAR", TEXT_MAIN, scale=1)
    draw_text(arr, 22, 236, "TAPERING TRAIL SELLS BLADE VELOCITY", TEXT_MUTED, scale=1)

    # Right panel: Enemy 3-4f telegraph + VFX charge staging
    draw_panel(arr, 246, 36, 222, 222)
    draw_text(arr, 256, 46, "ENEMY TELEGRAPH: 3-4F + CHARGE", ACCENT_CORAL, scale=1)
    fill_rect(arr, 256, 60, 88, 12, ACCENT_CORAL)
    fill_rect(arr, 346, 60, 34, 12, ACCENT_GOLD)
    fill_rect(arr, 382, 60, 62, 12, ACCENT_MINT)
    draw_text(arr, 266, 63, "TELEGRAPH 3-4F", SIL_OUTLINE, scale=1)
    draw_text(arr, 350, 63, "HIT", SIL_OUTLINE, scale=1)
    draw_text(arr, 392, 63, "RECOV", SIL_OUTLINE, scale=1)

    # Enemy coiled back + radial VFX charge sparks
    draw_ellipse(arr, 360, 154, 14, 18, SIL_FAR_DARK)
    draw_ellipse(arr, 356, 152, 11, 15, SIL_NEAR_SHAD)
    draw_ellipse(arr, 352, 126, 9, 8, SIL_NEAR_MID)
    draw_line(arr, 364, 144, 404, 124, SIL_NEAR_HI, thickness=5)
    # Weapon pulled back + VFX charge ring
    draw_line(arr, 404, 124, 424, 108, ACCENT_GOLD, thickness=4)
    cx_vfx, cy_vfx = 424, 108
    for ang in range(0, 360, 45):
        r1 = np.deg2rad(ang)
        draw_line(
            arr,
            int(round(cx_vfx + 10 * np.cos(r1))),
            int(round(cy_vfx + 10 * np.sin(r1))),
            int(round(cx_vfx + 22 * np.cos(r1))),
            int(round(cy_vfx + 22 * np.sin(r1))),
            ACCENT_GOLD if ang % 90 == 0 else ACCENT_CORAL,
            thickness=2,
        )
    draw_ellipse(arr, cx_vfx, cy_vfx, 5, 5, TEXT_MAIN)
    draw_text(arr, 256, 224, "3-4F COIL + VFX CHARGE RING", TEXT_MAIN, scale=1)
    draw_text(arr, 256, 236, "GIVES PLAYER CLEAR DODGE WINDOW", TEXT_MUTED, scale=1)

    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr004(out_path: Path) -> None:
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 10, "VR-004: 3D VOLUME PLANES + RECEDING LIMB DEPTH", ACCENT_GOLD, scale=2)
    draw_text(arr, 12, 24, "TOP/FRONT/SIDE/UNDER PLANES, OVERHANG SHADOW, FORESHORTENING", TEXT_MUTED, scale=1)

    # Left panel: 4-plane volume + overhang cast shadow
    draw_panel(arr, 12, 36, 222, 222)
    draw_text(arr, 22, 46, "4-PLANE VOLUME + OVERHANG SHADOW", ACCENT_CYAN, scale=1)
    # Light arrow
    draw_line(arr, 34, 68, 58, 84, ACCENT_GOLD, thickness=2)
    fill_rect(arr, 56, 82, 4, 4, ACCENT_GOLD)
    draw_text(arr, 24, 60, "LIGHT", ACCENT_GOLD, scale=1)

    # 3D isometric-like block with overhang cap
    # Top plane (brightest)
    draw_polygon(arr, [(74, 100), (146, 86), (186, 106), (114, 120)], SIL_NEAR_HI)
    # Front plane (midtone)
    draw_polygon(arr, [(74, 100), (114, 120), (114, 186), (74, 166)], SIL_NEAR_MID)
    # Side plane (shadow mid)
    draw_polygon(arr, [(114, 120), (186, 106), (186, 172), (114, 186)], SIL_NEAR_SHAD)
    # Overhang cast shadow strip under lip
    draw_polygon(arr, [(74, 116), (114, 136), (186, 122), (186, 132), (114, 146), (74, 126)], SIL_FAR_DARK)
    # Under plane ledge (deepest shadow)
    draw_polygon(arr, [(74, 166), (114, 186), (186, 172), (146, 192)], SIL_OUTLINE)

    draw_text(arr, 124, 94, "TOP", SIL_OUTLINE, scale=1)
    draw_text(arr, 79, 146, "FRONT", TEXT_MAIN, scale=1)
    draw_text(arr, 134, 146, "SIDE", TEXT_MAIN, scale=1)
    draw_text(arr, 22, 206, "OVERHANG CASTS CRISP SHADOW BAND", ACCENT_GOLD, scale=1)
    draw_text(arr, 22, 220, "UNDER PLANE = DEEPEST CORE SHADOW", TEXT_MUTED, scale=1)

    # Right panel: Receding limb darkening + foreshortening
    draw_panel(arr, 246, 36, 222, 222)
    draw_text(arr, 256, 46, "LIMB DEPTH + FORESHORTENING", ACCENT_MINT, scale=1)

    # Far/receding limb (darkened)
    draw_line(arr, 314, 104, 282, 132, SIL_FAR_DARK, thickness=10)
    draw_text(arr, 256, 88, "FAR LIMB -30% VAL", TEXT_MUTED, scale=1)

    # Torso cylinder
    draw_ellipse(arr, 338, 124, 22, 34, SIL_NEAR_SHAD)
    draw_ellipse(arr, 334, 122, 16, 28, SIL_NEAR_MID)

    # Foreshortened near arm (overlapping rings pointing toward viewer)
    draw_ellipse(arr, 358, 124, 12, 12, SIL_NEAR_SHAD)
    draw_ellipse(arr, 372, 130, 13, 13, SIL_NEAR_MID)
    draw_ellipse(arr, 388, 136, 14, 14, SIL_NEAR_HI)
    draw_text(arr, 352, 88, "NEAR LIMB BRIGHT", ACCENT_CYAN, scale=1)
    draw_text(arr, 256, 206, "OVERLAPPING CUFFS = FORESHORTENING", ACCENT_GOLD, scale=1)
    draw_text(arr, 256, 220, "COMPRESS LENGTH, KEEP THICKNESS", TEXT_MUTED, scale=1)

    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr005(out_path: Path) -> None:
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 10, "VR-005: BG / MG / FG 3-PLANE ATMOSPHERIC DEPTH", ACCENT_GOLD, scale=2)
    draw_text(arr, 12, 24, "VALUE SEPARATION, CONTRAST FALLOFF, SILHOUETTE READABILITY", TEXT_MUTED, scale=1)

    draw_panel(arr, 12, 36, 336, 196)
    # Sky gradient bands (BG)
    fill_rect(arr, 13, 37, 334, 52, (64, 86, 120, 255))
    fill_rect(arr, 13, 89, 334, 82, (86, 110, 144, 255))
    # BG distant mountains (low contrast, sky-tinted, zero dark outlines)
    bg_mtn: RGBA = (102, 124, 154, 255)
    draw_polygon(arr, [(13, 175), (13, 142), (70, 82), (138, 138), (212, 74), (294, 136), (347, 94), (347, 175)], bg_mtn)

    # MG playable ground + silhouette structures (medium contrast)
    mg_hill: RGBA = (54, 82, 92, 255)
    mg_hi: RGBA = (78, 118, 124, 255)
    draw_polygon(arr, [(13, 174), (110, 154), (240, 160), (347, 146), (347, 231), (13, 231)], mg_hill)
    fill_rect(arr, 13, 168, 334, 6, mg_hi)
    # MG playable silhouette tree/pillar
    fill_rect(arr, 174, 124, 14, 46, (44, 64, 72, 255))
    draw_ellipse(arr, 181, 116, 26, 18, (64, 104, 102, 255))
    draw_ellipse(arr, 178, 110, 18, 12, (94, 144, 132, 255))

    # FG framing silhouettes (highest contrast, deepest darks at edges)
    fg_dark: RGBA = (16, 20, 28, 255)
    fg_rim: RGBA = (46, 58, 76, 255)
    draw_polygon(arr, [(13, 140), (48, 178), (74, 231), (13, 231)], fg_dark)
    draw_polygon(arr, [(347, 128), (308, 184), (288, 231), (347, 231)], fg_dark)
    draw_line(arr, 13, 140, 48, 178, fg_rim, thickness=2)
    draw_line(arr, 347, 128, 308, 184, fg_rim, thickness=2)

    draw_text(arr, 20, 44, "BG: LOW CONTRAST / SKY-TINTED", TEXT_MAIN, scale=1)
    draw_text(arr, 122, 182, "MG: PLAYABLE MID-CONTRAST", ACCENT_MINT, scale=1)
    draw_text(arr, 18, 218, "FG: DARK FRAME", ACCENT_GOLD, scale=1)

    # Right panel: Value / Contrast Ladder
    draw_panel(arr, 356, 36, 112, 196)
    draw_text(arr, 364, 46, "CONTRAST METER", ACCENT_CYAN, scale=1)
    bands = [
        ("BG FAR", (102, 124, 154, 255), "15%"),
        ("MG PLAY", (78, 118, 124, 255), "55%"),
        ("FG NEAR", (18, 22, 30, 255), "95%"),
    ]
    for i, (nm, col, pct) in enumerate(bands):
        by = 72 + i * 48
        fill_rect(arr, 366, by, 92, 28, col)
        draw_rect_border(arr, 366, by, 92, 28, PANEL_BORDER)
        draw_text(arr, 370, by + 10, f"{nm} {pct}", TEXT_MAIN, scale=1)

    draw_panel(arr, 12, 238, 456, 20)
    draw_text(arr, 22, 245, "RULE: VALUE CONTRAST + EDGE SHARPNESS INCREASE BG < MG < FG", TEXT_MAIN, scale=1)
    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr006(out_path: Path) -> None:
    """VR-006: Crunchy High-to-Low Melee Attack Arc, Giant Serrated Smear Fan, Push-off Dust & 2x Hit-Stop."""
    arr = make_canvas(480, 270)
    draw_text(arr, 14, 10, "VR-006  CRUNCHY HIGH-TO-LOW ATTACK + SERRATED SMEAR FAN + 2X HIT-STOP", ACCENT_GOLD, scale=1)

    labels = [
        ("1 READY", "110MS", TEXT_MUTED),
        ("2 HIGH COIL", "135MS", ACCENT_GOLD),
        ("3 SMEAR FAN", "55MS", ACCENT_CYAN),
        ("4 HIT-STOP", "140MS", ACCENT_CORAL),
        ("5 FOLLOW", "75MS", ACCENT_MINT),
        ("6 RECOVER", "110MS", TEXT_MUTED),
    ]
    pw, ph = 72, 178
    for i, (title, ms_s, col_t) in enumerate(labels):
        px = 12 + i * 76
        py = 30
        draw_panel(arr, px, py, pw, ph)
        draw_text(arr, px + 4, py + 6, title, col_t, scale=1)
        draw_text(arr, px + 4, py + 15, ms_s, TEXT_MAIN, scale=1)
        gy = py + 150
        draw_line(arr, px + 6, gy, px + pw - 7, gy, GRID_LINE)

        cx = px + 30
        # Simple stylized fighter silhouette + high-to-low blade + smear progression
        if i == 0:  # Ready
            fill_rect(arr, cx - 5, gy - 34, 10, 18, SIL_NEAR_MID)
            draw_ellipse(arr, cx, gy - 41, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 3, gy - 16, cx - 7, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 3, gy - 16, cx + 7, gy, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 5, gy - 26, cx + 18, gy - 34, ACCENT_GOLD, 2)
        elif i == 1:  # High coil anticipation (weapon raised HIGH behind shoulder)
            fill_rect(arr, cx - 9, gy - 32, 10, 17, SIL_NEAR_MID)
            draw_ellipse(arr, cx - 4, gy - 39, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 6, gy - 15, cx - 12, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 1, gy - 15, cx + 5, gy, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx - 4, gy - 30, cx - 16, gy - 68, ACCENT_GOLD, 3)
            draw_line(arr, cx - 16, gy - 68, cx + 16, gy - 54, ACCENT_GOLD, 1, dash=2)
        elif i == 2:  # Giant serrated smear fan (high -> low!) + pushoff dust
            fill_rect(arr, cx + 2, gy - 30, 11, 16, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 8, gy - 37, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx, gy - 14, cx - 14, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 8, gy - 14, cx + 14, gy, SIL_NEAR_SHAD, 3)
            # Giant filled serrated crescent wedge sweeping high-to-low
            draw_polygon(arr, [
                (cx - 12, gy - 70), (cx + 12, gy - 72), (cx + 34, gy - 48),
                (cx + 36, gy - 14), (cx + 16, gy - 18), (cx + 18, gy - 36),
                (cx + 6, gy - 52), (cx - 4, gy - 58),
            ], ACCENT_CYAN)
            draw_polygon(arr, [
                (cx + 8, gy - 68), (cx + 32, gy - 46), (cx + 34, gy - 16),
                (cx + 26, gy - 18), (cx + 24, gy - 42), (cx + 6, gy - 58),
            ], TEXT_MAIN)
            # Push-off foot dust behind rear heel
            draw_ellipse(arr, cx - 18, gy - 4, 6, 3, DUST_LIGHT)
            draw_ellipse(arr, cx - 23, gy - 8, 4, 2, DUST_MID)
        elif i == 3:  # Hit-stop hold + decaying serrated arc + directional splash
            fill_rect(arr, cx + 4, gy - 28, 11, 15, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 10, gy - 35, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx + 1, gy - 13, cx - 13, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 9, gy - 13, cx + 15, gy, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 12, gy - 22, cx + 30, gy - 10, ACCENT_GOLD, 3)
            draw_line(arr, cx + 22, gy - 48, cx + 34, gy - 24, ACCENT_CYAN, 2)
            draw_line(arr, cx + 34, gy - 24, cx + 28, gy - 8, TEXT_MAIN, 2)
            # Impact splash starburst at low strike tip
            draw_ellipse(arr, cx + 31, gy - 10, 4, 4, TEXT_MAIN)
            draw_line(arr, cx + 31, gy - 10, cx + 39, gy - 18, ACCENT_CORAL, 2)
            draw_line(arr, cx + 31, gy - 10, cx + 39, gy - 2, ACCENT_GOLD, 2)
            draw_line(arr, cx + 31, gy - 10, cx + 24, gy - 2, ACCENT_CORAL, 1)
        elif i == 4:  # Follow-through decay
            fill_rect(arr, cx + 2, gy - 30, 10, 16, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 7, gy - 37, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 1, gy - 14, cx - 10, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 7, gy - 14, cx + 12, gy, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 10, gy - 22, cx + 26, gy - 14, ACCENT_GOLD, 2)
            draw_line(arr, cx + 26, gy - 16, cx + 34, gy - 22, ACCENT_MINT, 1)
        else:  # Recover
            fill_rect(arr, cx - 4, gy - 34, 10, 18, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 1, gy - 41, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 2, gy - 16, cx - 6, gy, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 3, gy - 16, cx + 7, gy, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 5, gy - 26, cx + 18, gy - 33, ACCENT_GOLD, 2)

    draw_panel(arr, 12, 214, 456, 46)
    draw_text(arr, 20, 222, "RULE 1: SWING HIGH-TO-LOW (COIL ABOVE SHOULDER -> CLEAVE LOW FORWARD >= 1.35X REACH)", ACCENT_CYAN, scale=1)
    draw_text(arr, 20, 234, "RULE 2: GIANT SERRATED SMEAR FAN (55MS) -> 2X HIT-STOP (140MS) + SPLASH -> 3F DECAY", ACCENT_GOLD, scale=1)
    draw_text(arr, 20, 246, "RULE 3: ANCHOR LUNGE WITH FOOT PUSH-OFF DUST; CLEAR EPHEMERAL VFX BEFORE RECOVERY", TEXT_MAIN, scale=1)
    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr007(out_path: Path) -> None:
    """VR-007: Pixel Detail Density (2x2 Clusters + Inter-Part AO + Rim) vs Low-Poly Flat & Normal Relighting."""
    arr = make_canvas(480, 270)
    draw_text(arr, 14, 10, "VR-007  PIXEL CLUSTER DETAIL DENSITY, DEPTH AO, RIM + NORMAL MAP RELIGHTING", ACCENT_GOLD, scale=1)

    # Panel 1: Flat Low-Poly (BAD)
    draw_panel(arr, 12, 30, 146, 178)
    draw_text(arr, 20, 38, "BAD: FLAT 2-TONE LIMB", ACCENT_CORAL, scale=1)
    draw_text(arr, 20, 48, "LOW-POLY FEEL (<3 TONES)", TEXT_MUTED, scale=1)
    draw_ellipse(arr, 84, 124, 34, 52, SIL_OUTLINE)
    draw_ellipse(arr, 84, 124, 31, 49, SIL_NEAR_MID)
    fill_rect(arr, 54, 80, 14, 88, SIL_NEAR_SHAD)
    draw_text(arr, 20, 188, "MAX_CC > 75%  FAILS QA", ACCENT_CORAL, scale=1)

    # Panel 2: High-Detail 2x2 Clusters + Inter-Part AO + Crisp Rim (GOOD)
    draw_panel(arr, 166, 30, 148, 178)
    draw_text(arr, 174, 38, "GOOD: 4-TONE + AO + RIM", ACCENT_MINT, scale=1)
    draw_text(arr, 174, 48, "2X2 CLUSTERS + SEAMS", TEXT_MUTED, scale=1)
    draw_ellipse(arr, 240, 124, 34, 52, SIL_OUTLINE)
    draw_ellipse(arr, 240, 124, 31, 49, SIL_NEAR_MID)
    # Shadow side + depth AO band at socket
    draw_ellipse(arr, 254, 130, 20, 42, SIL_NEAR_SHAD)
    fill_rect(arr, 212, 76, 56, 8, SIL_FAR_DARK)  # Socket inter-part AO
    # Coherent 2x2 plate/muscle clusters + crisp specular rim on light-facing edge
    for ry in (92, 114, 136, 154):
        fill_rect(arr, 216, ry, 46, 4, SIL_FAR_DARK)  # Armor/chitin plate seam
        fill_rect(arr, 218, ry - 4, 18, 4, SIL_NEAR_HI)  # Bright specular cluster
    draw_line(arr, 212, 86, 210, 156, TEXT_MAIN, thickness=2)  # Crisp stepped rim
    draw_text(arr, 174, 188, "UV-LOCKED CLUSTERS PASS", ACCENT_MINT, scale=1)

    # Panel 3: Tangent-Space Normal Map (OpenGL +Y up)
    draw_panel(arr, 322, 30, 146, 178)
    draw_text(arr, 330, 38, "TANGENT _NORMAL.PNG", ACCENT_CYAN, scale=1)
    draw_text(arr, 330, 48, "UNITY URP +Y UP (OPENGL)", TEXT_MUTED, scale=1)
    cx, cy, rx, ry = 395, 124, 32, 48
    for yy in range(cy - ry, cy + ry + 1):
        for xx in range(cx - rx, cx + rx + 1):
            nx = (xx - cx) / float(rx)
            ny = -(yy - cy) / float(ry)  # OpenGL +Y up
            r2 = nx * nx + ny * ny
            if r2 <= 1.0:
                nz = (1.0 - r2) ** 0.5
                # Add subtle horizontal armor plate bump into ny
                if (yy - (cy - ry)) % 22 in (0, 1):
                    ny = max(-0.9, ny - 0.35)
                elif (yy - (cy - ry)) % 22 in (2, 3):
                    ny = min(0.9, ny + 0.35)
                nlen = (nx * nx + ny * ny + nz * nz) ** 0.5
                r_c = int(round((0.5 * (nx / nlen) + 0.5) * 255))
                g_c = int(round((0.5 * (ny / nlen) + 0.5) * 255))
                b_c = int(round((0.5 * (nz / nlen) + 0.5) * 255))
                arr[yy, xx] = (r_c, g_c, b_c, 255)
    draw_text(arr, 330, 188, "0PX ALPHA PARITY + _NORM", ACCENT_CYAN, scale=1)

    draw_panel(arr, 12, 214, 456, 46)
    draw_text(arr, 20, 222, "RULE 1: LARGE PARTS (>=80PX INTERIOR) NEED >=3 TONES + COHERENT 2X2 CLUSTERS (NO NOISE)", ACCENT_CYAN, scale=1)
    draw_text(arr, 20, 234, "RULE 2: USE INTER-PART DEPTH AO AT SOCKETS + CRISP STEPPED RIM ON LIGHT-FACING EDGES", ACCENT_GOLD, scale=1)
    draw_text(arr, 20, 246, "RULE 3: EXPORT --NORMAL-MAPS (OPENGL +Y UP) FOR DEAD-CELLS-STYLE DYNAMIC 2D RELIGHTING", TEXT_MAIN, scale=1)
    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def render_vr008(out_path: Path) -> None:
    """VR-008: Fixed ground_y Floor Lock, 4-Beat Punchy Combat VFX Progression, and 3-Sheet --split-vfx Depth Stack."""
    arr = make_canvas(480, 270)
    draw_text(arr, 12, 8, "VR-008  PUNCHY 4-BEAT VFX, FIXED GROUND-Y LOCK + SPLIT-VFX STACK", ACCENT_GOLD, scale=1)

    # ------------------------------------------------------------------
    # Top row: 4-beat combat VFX progression (4 panels across x=12..468)
    # ------------------------------------------------------------------
    beats = [
        ("1 ANTICIPATION", "MICRO-CHARGE", ACCENT_GOLD),
        ("2 CONTACT / HIT", "WHITE-POP + RIM", ACCENT_CORAL),
        ("3 FOLLOW-THRU", "ERODE 0.55+WAVE", ACCENT_CYAN),
        ("4 RECOVERY", "EMBERS -> CLEAR", ACCENT_MINT),
    ]
    pw, ph = 111, 124
    py = 22
    gy = py + 104  # Floor line y=126

    for i, (title, sub, col_t) in enumerate(beats):
        px = 12 + i * (pw + 4)
        draw_panel(arr, px, py, pw, ph)
        draw_text(arr, px + 5, py + 5, title, col_t, scale=1)
        draw_text(arr, px + 5, py + 13, sub, TEXT_MUTED, scale=1)
        # Green fixed ground_y floor plane
        draw_line(arr, px + 5, gy, px + pw - 6, gy, ACCENT_MINT, thickness=1)
        if i == 0:
            draw_text(arr, px + 6, gy + 5, "GROUND-Y FLOOR", ACCENT_MINT, scale=1)
        elif i == 1:
            draw_text(arr, px + 6, gy + 5, "RIM ON DETAIL", ACCENT_CORAL, scale=1)
        elif i == 2:
            draw_text(arr, px + 6, gy + 5, "CLAMP Y<=FLOOR", ACCENT_CYAN, scale=1)
        else:
            draw_text(arr, px + 6, gy + 5, "VFX-CLEAR DONE", TEXT_MUTED, scale=1)

        cx = px + 36
        if i == 0:
            # Coiled fighter with blade raised high behind shoulder + micro-charge star + rear pushoff dust
            draw_ellipse(arr, cx - 16, gy - 3, 5, 2, DUST_MID)
            fill_rect(arr, cx - 7, gy - 27, 10, 14, SIL_NEAR_MID)
            fill_rect(arr, cx - 7, gy - 27, 3, 14, SIL_NEAR_SHAD)
            draw_ellipse(arr, cx - 2, gy - 33, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 5, gy - 13, cx - 11, gy - 1, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 1, gy - 13, cx + 6, gy - 1, SIL_NEAR_SHAD, 3)
            # Raised sword
            draw_line(arr, cx - 3, gy - 24, cx - 14, gy - 54, ACCENT_GOLD, 3)
            draw_line(arr, cx - 3, gy - 24, cx - 13, gy - 52, TEXT_MAIN, 1)
            # Micro-charge starburst at tip
            tx, ty = cx - 14, gy - 55
            draw_line(arr, tx - 8, ty, tx + 8, ty, ACCENT_GOLD, 1)
            draw_line(arr, tx, ty - 8, tx, ty + 8, ACCENT_GOLD, 1)
            draw_line(arr, tx - 5, ty - 5, tx + 5, ty + 5, ACCENT_CYAN, 1)
            draw_line(arr, tx - 5, ty + 5, tx + 5, ty - 5, ACCENT_CYAN, 1)
            fill_rect(arr, tx - 1, ty - 1, 3, 3, TEXT_MAIN)
        elif i == 1:
            # Lunged strike + white-hot crescent vfx_trail + white_pop + rim_flare on fighter front edge
            draw_ellipse(arr, cx - 18, gy - 3, 6, 3, DUST_LIGHT)
            fill_rect(arr, cx - 2, gy - 25, 11, 13, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 4, gy - 31, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx, gy - 12, cx - 12, gy - 1, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 6, gy - 12, cx + 14, gy - 1, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 8, gy - 20, cx + 32, gy - 16, ACCENT_GOLD, 3)
            # Rim flare hugging the front silhouette contour (detail_overlay)
            fill_rect(arr, cx + 8, gy - 34, 2, 6, ACCENT_GOLD)
            fill_rect(arr, cx + 9, gy - 33, 1, 4, TEXT_MAIN)
            fill_rect(arr, cx + 9, gy - 25, 2, 12, ACCENT_GOLD)
            fill_rect(arr, cx + 10, gy - 24, 1, 8, TEXT_MAIN)
            draw_line(arr, cx + 8, gy - 12, cx + 15, gy - 2, ACCENT_GOLD, 1)
            # High-contrast crescent vfx_trail (cyan body + crisp white-hot leading edge)
            draw_polygon(
                arr,
                [
                    (cx + 8, gy - 60),
                    (cx + 30, gy - 58),
                    (cx + 52, gy - 38),
                    (cx + 56, gy - 14),
                    (cx + 40, gy - 15),
                    (cx + 37, gy - 34),
                    (cx + 22, gy - 47),
                    (cx + 12, gy - 52),
                ],
                ACCENT_CYAN,
            )
            draw_polygon(
                arr,
                [
                    (cx + 22, gy - 58),
                    (cx + 34, gy - 55),
                    (cx + 53, gy - 37),
                    (cx + 56, gy - 14),
                    (cx + 49, gy - 15),
                    (cx + 46, gy - 35),
                    (cx + 28, gy - 51),
                ],
                TEXT_MAIN,
            )
            # White-pop impact core + ring + cardinal glints at strike tip
            wx, wy = cx + 48, gy - 17
            draw_ellipse(arr, wx, wy, 9, 9, ACCENT_CORAL)
            draw_ellipse(arr, wx, wy, 7, 7, PANEL_BG)
            draw_ellipse(arr, wx, wy, 4, 4, TEXT_MAIN)
            draw_line(arr, wx - 12, wy, wx - 9, wy, TEXT_MAIN, 1)
            draw_line(arr, wx + 9, wy, wx + 12, wy, TEXT_MAIN, 1)
            draw_line(arr, wx, wy - 12, wx, wy - 9, TEXT_MAIN, 1)
            draw_line(arr, wx, wy + 9, wx, wy + 12, TEXT_MAIN, 1)
        elif i == 2:
            # Follow-through: Bayer-eroded chipped tail (erode 0.55) + velocity sparks + floor-clamped shockwave
            fill_rect(arr, cx - 1, gy - 25, 11, 13, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 4, gy - 31, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx, gy - 12, cx - 11, gy - 1, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 6, gy - 12, cx + 13, gy - 1, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 8, gy - 19, cx + 28, gy - 12, ACCENT_GOLD, 2)
            # Eroded chipped smear tail (deliberate stepped cutouts, not a flat sticker)
            chip_pts = [
                (cx + 24, gy - 54, 4, 3, ACCENT_CYAN),
                (cx + 31, gy - 50, 5, 3, ACCENT_CYAN),
                (cx + 38, gy - 43, 6, 4, ACCENT_CYAN),
                (cx + 44, gy - 34, 5, 5, TEXT_MAIN),
                (cx + 46, gy - 25, 4, 5, TEXT_MAIN),
                (cx + 34, gy - 47, 3, 2, TEXT_MAIN),
                (cx + 41, gy - 38, 3, 3, ACCENT_CYAN),
                (cx + 39, gy - 29, 3, 2, ACCENT_CYAN),
                (cx + 27, gy - 42, 2, 2, ACCENT_CYAN),
                (cx + 33, gy - 33, 2, 2, ACCENT_CYAN),
            ]
            for bx, by, bw, bh, bcol in chip_pts:
                fill_rect(arr, bx, by, bw, bh, bcol)
            # Velocity-aligned 2x2 sparks radiating forward
            for sx0, sy0, sx1, sy1, scol in (
                (cx + 34, gy - 16, cx + 54, gy - 24, ACCENT_GOLD),
                (cx + 36, gy - 12, cx + 58, gy - 14, TEXT_MAIN),
                (cx + 32, gy - 10, cx + 52, gy - 6, ACCENT_CORAL),
            ):
                draw_line(arr, sx0, sy0, sx1, sy1, scol, 1)
                fill_rect(arr, sx1 - 1, sy1 - 1, 2, 2, TEXT_MAIN)
            # Flattened perspective ground shockwave strictly clamped to y <= gy
            swx, swy = cx + 26, gy - 4
            for deg in range(0, 360, 8):
                rad = np.deg2rad(deg)
                ox = int(round(swx + 24 * np.cos(rad)))
                oy = int(round(swy + 3.5 * np.sin(rad)))
                if oy <= gy:
                    fill_rect(arr, ox, oy, 2, 1, ACCENT_CYAN if deg >= 180 else TEXT_MAIN)
            # Upward stone debris chips above shockwave
            fill_rect(arr, swx - 16, gy - 9, 2, 2, DUST_LIGHT)
            fill_rect(arr, swx + 12, gy - 11, 2, 2, DUST_LIGHT)
            fill_rect(arr, swx + 21, gy - 7, 2, 2, ACCENT_GOLD)
        else:
            # Recovery: clean silhouette returning to guard + tiny cooling embers
            fill_rect(arr, cx - 4, gy - 27, 10, 14, SIL_NEAR_MID)
            draw_ellipse(arr, cx + 1, gy - 33, 5, 5, SIL_NEAR_HI)
            draw_line(arr, cx - 2, gy - 13, cx - 7, gy - 1, SIL_FAR_DARK, 3)
            draw_line(arr, cx + 3, gy - 13, cx + 8, gy - 1, SIL_NEAR_SHAD, 3)
            draw_line(arr, cx + 5, gy - 22, cx + 20, gy - 28, ACCENT_GOLD, 2)
            # Tiny dissipating embers only
            fill_rect(arr, cx + 30, gy - 38, 2, 2, ACCENT_GOLD)
            fill_rect(arr, cx + 42, gy - 48, 2, 1, ACCENT_CORAL)
            fill_rect(arr, cx + 38, gy - 28, 1, 1, TEXT_MAIN)
            fill_rect(arr, cx + 48, gy - 34, 1, 1, ACCENT_GOLD)

    # ------------------------------------------------------------------
    # Bottom-Left Panel: Fixed Floor Plane ground_y (GOOD vs BAD)
    # ------------------------------------------------------------------
    bl_x, bl_y, bl_w, bl_h = 12, 152, 224, 108
    draw_panel(arr, bl_x, bl_y, bl_w, bl_h)
    draw_text(arr, bl_x + 6, bl_y + 6, "FIXED FLOOR PLANE (GROUND-Y)", ACCENT_MINT, scale=1)

    # Divider between GOOD (left) and BAD (right)
    div_x = bl_x + 126
    draw_line(arr, div_x, bl_y + 18, div_x, bl_y + bl_h - 14, PANEL_BORDER, thickness=1)

    floor_y = bl_y + 78  # y = 230
    draw_line(arr, bl_x + 8, floor_y, div_x - 6, floor_y, ACCENT_MINT, thickness=1)
    draw_line(arr, div_x + 6, floor_y, bl_x + bl_w - 8, floor_y, ACCENT_CORAL, thickness=1)

    # GOOD subpanel: planted pose + upward hop pose (both max_y <= ground_y)
    draw_text(arr, bl_x + 8, bl_y + 18, "GOOD: 0PX SINK", ACCENT_MINT, scale=1)
    # Planted fighter on floor_y
    gx1 = bl_x + 30
    fill_rect(arr, gx1 - 4, floor_y - 24, 8, 12, SIL_NEAR_MID)
    draw_ellipse(arr, gx1, floor_y - 29, 4, 4, SIL_NEAR_HI)
    draw_line(arr, gx1 - 2, floor_y - 12, gx1 - 5, floor_y - 1, SIL_FAR_DARK, 2)
    draw_line(arr, gx1 + 2, floor_y - 12, gx1 + 5, floor_y - 1, SIL_NEAR_SHAD, 2)
    # Upward hop fighter lifted 12px above floor_y
    gx2 = bl_x + 88
    hop_y = floor_y - 12
    fill_rect(arr, gx2 - 4, hop_y - 24, 8, 12, SIL_NEAR_MID)
    draw_ellipse(arr, gx2, hop_y - 29, 4, 4, SIL_NEAR_HI)
    draw_line(arr, gx2 - 2, hop_y - 12, gx2 - 6, hop_y - 3, SIL_FAR_DARK, 2)
    draw_line(arr, gx2 + 2, hop_y - 12, gx2 + 6, hop_y - 4, SIL_NEAR_SHAD, 2)
    # Upward green lift arrow
    draw_line(arr, gx2, floor_y - 2, gx2, hop_y + 1, ACCENT_MINT, 1)
    fill_rect(arr, gx2 - 1, hop_y + 2, 3, 1, ACCENT_MINT)
    draw_text(arr, bl_x + 56, floor_y - 9, "UP OK", ACCENT_MINT, scale=1)
    draw_text(arr, bl_x + 8, bl_y + 88, "HOP/RUN LIFT OK", TEXT_MAIN, scale=1)
    draw_text(arr, bl_x + 8, bl_y + 96, "MAX-Y <= GROUND-Y", ACCENT_MINT, scale=1)

    # BAD subpanel: +2px foot sink below ground_y flagged red
    draw_text(arr, div_x + 6, bl_y + 18, "BAD: +2PX SINK", ACCENT_CORAL, scale=1)
    bx = div_x + 48
    fill_rect(arr, bx - 4, floor_y - 18, 8, 12, SIL_NEAR_MID)
    draw_ellipse(arr, bx, floor_y - 23, 4, 4, SIL_NEAR_HI)
    draw_line(arr, bx - 2, floor_y - 6, bx - 6, floor_y + 5, SIL_FAR_DARK, 2)
    draw_line(arr, bx + 2, floor_y - 6, bx + 6, floor_y + 6, SIL_NEAR_SHAD, 2)
    # Red penetration highlight strictly below floor_y
    fill_rect(arr, bx - 8, floor_y + 1, 17, 6, (140, 32, 36, 255))
    draw_line(arr, bx - 4, floor_y + 1, bx - 6, floor_y + 5, ACCENT_CORAL, 2)
    draw_line(arr, bx + 4, floor_y + 1, bx + 6, floor_y + 6, ACCENT_CORAL, 2)
    draw_rect_border(arr, bx - 10, floor_y + 1, 21, 8, ACCENT_CORAL)
    draw_text(arr, div_x + 6, bl_y + 88, "DOWN PENETRATION", ACCENT_CORAL, scale=1)
    draw_text(arr, div_x + 6, bl_y + 96, "T2 HARD FAIL", ACCENT_CORAL, scale=1)

    # ------------------------------------------------------------------
    # Bottom-Right Panel: 3-Sheet --split-vfx Depth Stack
    # ------------------------------------------------------------------
    br_x, br_y, br_w, br_h = 244, 152, 224, 108
    draw_panel(arr, br_x, br_y, br_w, br_h)
    draw_text(arr, br_x + 6, br_y + 6, "3-SHEET --SPLIT-VFX DEPTH STACK", ACCENT_CYAN, scale=1)

    cards = [
        ("VFX-BACK", "Z=-1 UNLIT", ACCENT_GOLD),
        ("BODY+DETAIL", "Z=0 LIT+NRM", ACCENT_MINT),
        ("VFX-FRONT", "Z=+1 UNLIT", ACCENT_CORAL),
    ]
    cw, ch = 62, 50
    cy_card = br_y + 19
    for idx_c, (cname, csub, ccol) in enumerate(cards):
        cx_card = br_x + 8 + idx_c * 72
        draw_panel(arr, cx_card, cy_card, cw, ch, bg=BG_DARK, border=ccol)
        draw_text(arr, cx_card + 4, cy_card + 4, cname, ccol, scale=1)
        draw_text(arr, cx_card + 4, cy_card + ch + 4, csub, TEXT_MUTED, scale=1)

        mid_x = cx_card + cw // 2
        mid_y = cy_card + 31
        if idx_c == 0:
            # vfx_back: rear energy crescent glow & pushoff dust behind fighter
            draw_ellipse(arr, mid_x - 4, mid_y, 14, 11, (48, 66, 112, 255))
            draw_ellipse(arr, mid_x, mid_y, 10, 8, BG_DARK)
            draw_line(arr, mid_x - 16, mid_y + 8, mid_x + 12, mid_y - 10, ACCENT_GOLD, 2)
            draw_ellipse(arr, mid_x - 14, mid_y + 11, 5, 2, DUST_MID)
        elif idx_c == 1:
            # body + detail_overlay + normal badge
            fill_rect(arr, mid_x - 5, mid_y - 6, 10, 12, SIL_NEAR_MID)
            draw_ellipse(arr, mid_x, mid_y - 11, 5, 4, SIL_NEAR_HI)
            draw_line(arr, mid_x - 3, mid_y + 6, mid_x - 7, mid_y + 14, SIL_FAR_DARK, 2)
            draw_line(arr, mid_x + 3, mid_y + 6, mid_x + 7, mid_y + 14, SIL_NEAR_SHAD, 2)
            # rim_flare hugging body contour on detail_overlay
            fill_rect(arr, mid_x + 4, mid_y - 13, 2, 5, ACCENT_GOLD)
            fill_rect(arr, mid_x + 5, mid_y - 6, 2, 11, ACCENT_GOLD)
            fill_rect(arr, mid_x + 6, mid_y - 5, 1, 7, TEXT_MAIN)
            # mini tangent-normal swatch in corner
            fill_rect(arr, cx_card + cw - 12, cy_card + 12, 9, 9, (128, 128, 255, 255))
            fill_rect(arr, cx_card + cw - 11, cy_card + 13, 4, 4, (90, 175, 250, 255))
        else:
            # vfx_front: hot crescent trail + white_pop + sparks
            draw_polygon(
                arr,
                [
                    (mid_x - 14, mid_y - 15),
                    (mid_x + 4, mid_y - 12),
                    (mid_x + 18, mid_y + 4),
                    (mid_x + 11, mid_y + 12),
                    (mid_x + 5, mid_y - 2),
                    (mid_x - 8, mid_y - 9),
                ],
                ACCENT_CYAN,
            )
            draw_line(arr, mid_x + 2, mid_y - 12, mid_x + 17, mid_y + 4, TEXT_MAIN, 2)
            draw_ellipse(arr, mid_x + 12, mid_y + 7, 4, 4, TEXT_MAIN)
            fill_rect(arr, mid_x + 19, mid_y - 2, 2, 2, ACCENT_GOLD)
            fill_rect(arr, mid_x + 20, mid_y + 11, 2, 2, ACCENT_CORAL)

        # Arrow between cards
        if idx_c < 2:
            ax0 = cx_card + cw + 2
            ay0 = cy_card + ch // 2
            draw_line(arr, ax0, ay0, ax0 + 6, ay0, TEXT_MAIN, 1)
            fill_rect(arr, ax0 + 4, ay0 - 2, 1, 5, TEXT_MAIN)
            fill_rect(arr, ax0 + 5, ay0 - 1, 1, 3, TEXT_MAIN)

    draw_text(arr, br_x + 8, br_y + 88, "0PX COMPOSITE DIFF VS SHEET", TEXT_MAIN, scale=1)
    draw_text(arr, br_x + 8, br_y + 96, "BODY-NORMAL + COMBAT EVENTS", ACCENT_CYAN, scale=1)

    Image.fromarray(arr, "RGBA").save(out_path, "PNG")


def generate_all(out_root: Path) -> List[Path]:
    targets = [
        (out_root / "Animation Principles" / "VR-001_run_8_6_4_torso_yaw.png", render_vr001),
        (out_root / "Animation Principles" / "VR-002_jump_5phase_squash.png", render_vr002),
        (out_root / "Animation Principles" / "VR-003_attack_hero_vs_enemy_smear.png", render_vr003),
        (out_root / "Pixel Clusters Shading" / "VR-004_3d_volume_planes_limb_depth.png", render_vr004),
        (out_root / "Background" / "VR-005_bg_3plane_atmospheric_depth.png", render_vr005),
        (out_root / "Animation Principles" / "VR-006_crunchy_attack_high_to_low_smear.png", render_vr006),
        (out_root / "Pixel Clusters Shading" / "VR-007_pixel_detail_density_and_normal_shading.png", render_vr007),
        (out_root / "Animation Principles" / "VR-008_punchy_vfx_and_ground_lock.png", render_vr008),
    ]
    created: List[Path] = []
    for path, fn in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        fn(path)
        created.append(path)
    return created


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate VR-001..VR-008 MIT owner-original schematic PNGs.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "skills" / "pixelsmith" / "references" / "visual",
        help="Target visual reference root directory",
    )
    args = parser.parse_args(argv)
    created = generate_all(args.out_dir)
    for p in created:
        print(p.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
