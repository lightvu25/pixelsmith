"""Static checks for a single sprite grid.

These checks catch *mechanical* problems (stray pixels, near-duplicate palette
entries, disconnected fragments). They do not judge whether the art is good.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import numpy as np

from .grid import TRANSPARENT, Grid
from .palette import CHARSET, delta_e, to_hex

Finding = Dict[str, object]


def orphan_pixels(data: np.ndarray) -> List[Tuple[int, int]]:
    """Opaque pixels with no same-color pixel among their 8 neighbors, as (x, y)."""
    h, w = data.shape
    padded = np.full((h + 2, w + 2), TRANSPARENT, dtype=np.int16)
    padded[1:-1, 1:-1] = data
    has_same = np.zeros((h, w), dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if (dy, dx) == (0, 0):
                continue
            has_same |= padded[1 + dy : 1 + dy + h, 1 + dx : 1 + dx + w] == data
    ys, xs = np.nonzero((data >= 0) & ~has_same)
    return [(int(x), int(y)) for y, x in zip(ys, xs)]


def components(data: np.ndarray) -> List[List[Tuple[int, int]]]:
    """8-connected components of opaque pixels (any color), as lists of (x, y)."""
    h, w = data.shape
    opaque = (data >= 0).tolist()
    seen = [[False] * w for _ in range(h)]
    comps: List[List[Tuple[int, int]]] = []
    for y0 in range(h):
        row_op = opaque[y0]
        row_seen = seen[y0]
        for x0 in range(w):
            if not row_op[x0] or row_seen[x0]:
                continue
            stack = [(x0, y0)]
            row_seen[x0] = True
            comp = []
            while stack:
                x, y = stack.pop()
                comp.append((x, y))
                for ny in (y - 1, y, y + 1):
                    if 0 <= ny < h:
                        op_ny = opaque[ny]
                        seen_ny = seen[ny]
                        for nx in (x - 1, x, x + 1):
                            if 0 <= nx < w and op_ny[nx] and not seen_ny[nx]:
                                seen_ny[nx] = True
                                stack.append((nx, ny))
            comps.append(comp)
    return comps


def lint_grid(g: Grid, near_duplicate_de: float = 6.0, max_listed: int = 8) -> dict:
    """Return a report dict with metrics and findings (level: warn | info)."""
    findings: List[Finding] = []
    used = sorted({int(v) for v in np.unique(g.data) if v >= 0})
    unused = [i for i in range(len(g.palette)) if i not in used]
    opaque = int((g.data >= 0).sum())
    bbox = g.bbox()

    if opaque == 0:
        findings.append({"level": "warn", "code": "empty", "message": "sprite has no opaque pixels"})

    orphans = orphan_pixels(g.data)
    if orphans:
        listed = ", ".join(f"({x},{y})" for x, y in orphans[:max_listed])
        more = f" +{len(orphans) - max_listed} more" if len(orphans) > max_listed else ""
        findings.append(
            {
                "level": "warn",
                "code": "orphan-pixels",
                "count": len(orphans),
                "message": f"{len(orphans)} isolated pixel(s) with no same-color neighbor: {listed}{more}. "
                "Fine if intentional (eye glint, sparkle); otherwise merge or remove.",
            }
        )

    comps = components(g.data)
    small = [c for c in comps if len(c) <= 2]
    if len(comps) > 1 and small:
        findings.append(
            {
                "level": "warn",
                "code": "stray-fragments",
                "count": len(small),
                "message": f"{len(small)} disconnected fragment(s) of 2 pixels or fewer "
                f"(first at {small[0][0]}); sprite has {len(comps)} separate parts in total.",
            }
        )

    dupes = []
    for i in used:
        for j in used:
            if j > i and delta_e(g.palette[i], g.palette[j]) < near_duplicate_de:
                dupes.append((i, j))
    for i, j in dupes:
        findings.append(
            {
                "level": "warn",
                "code": "near-duplicate-colors",
                "message": f"palette {CHARSET[i]} ({to_hex(g.palette[i])}) and {CHARSET[j]} "
                f"({to_hex(g.palette[j])}) are almost identical; merge them or separate them.",
            }
        )

    if unused:
        findings.append(
            {
                "level": "info",
                "code": "unused-palette",
                "message": "unused palette entries: " + ", ".join(CHARSET[i] for i in unused),
            }
        )

    return {
        "size": [g.width, g.height],
        "palette_size": len(g.palette),
        "colors_used": len(used),
        "opaque_pixels": opaque,
        "bbox": list(bbox) if bbox else None,
        "orphans": len(orphans),
        "parts": len(comps),
        "findings": findings,
    }


def format_report(report: dict, name: str = "") -> str:
    head = f"{name + ': ' if name else ''}{report['size'][0]}x{report['size'][1]}, "
    head += f"{report['colors_used']}/{report['palette_size']} colors used, {report['opaque_pixels']} opaque px"
    lines = [head]
    warns = [f for f in report["findings"] if f["level"] == "warn"]
    infos = [f for f in report["findings"] if f["level"] == "info"]
    if not warns:
        lines.append("OK: no warnings")
    for f in warns:
        lines.append(f"WARN [{f['code']}] {f['message']}")
    for f in infos:
        lines.append(f"info [{f['code']}] {f['message']}")
    return "\n".join(lines)
