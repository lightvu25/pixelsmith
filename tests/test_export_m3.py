"""M3 Layered PNG Export, Closed Manifest, Isolated Export-Root & POSIX dir_fd Tests."""
from __future__ import annotations

import errno
import io
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pytest
from PIL import Image

from pixelsmith import anim as anim_mod
from pixelsmith import cli
from pixelsmith import export_layers
from pixelsmith import layers as layers_mod
from pixelsmith.anatomy import SpecError
from pixelsmith.grid import Grid

ROOT = Path(__file__).resolve().parent.parent
SLIME = ROOT / "examples" / "slime"
TREE = ROOT / "examples" / "tree_enemy"
PALETTE = [(20, 20, 30), (200, 80, 60), (60, 180, 90), (80, 140, 230), (235, 210, 90)]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_ws(tmp_path: Path, name: str = "ws") -> Path:
    ws = tmp_path / name
    ws.mkdir(parents=True, exist_ok=True)
    (ws / ".git").mkdir(exist_ok=True)
    return ws


def _write_grid(path: Path, arr: np.ndarray, palette: Optional[List[Tuple[int, int, int]]] = None) -> None:
    Grid(arr.astype(np.int32), palette or PALETTE).save(str(path))


def _make_layered_ws(
    tmp_path: Path,
    name: str = "layered_ws",
    *,
    include_invisible: bool = False,
    include_underpaint: bool = False,
    pivot: str = "bottom",
    direction: str = "forward",
    loop: bool = True,
) -> Tuple[Path, Path]:
    """Create a 6x6 2- or 3-layer workspace with optional underpainting and events."""
    ws = _make_ws(tmp_path, name)
    c = np.full((6, 6), -1, dtype=np.int16)
    p = np.full((6, 6), -1, dtype=np.int16)
    s = np.full((6, 6), -1, dtype=np.int16)

    # body part (idx=0): pixels at (1..2, 2..3), seg_body=0
    c[2:4, 1:3] = 0
    p[2:4, 1:3] = 0
    s[2:4, 1:3] = 0

    # arm part (idx=1): pixels at (3..4, 2..3), seg_arm=1; overlaps (2,2) if underpainted
    c[2:4, 3:5] = 1
    p[2:4, 3:5] = 1
    s[2:4, 3:5] = 1

    # optional invis part (idx=2): pixel at (0, 0) on invisible layer
    parts_def: Dict[str, Any] = {
        "body": {"parent": None, "mirror_of": None, "is_attachment_unit": False, "topology": "single", "connectivity": 8},
        "arm": {"parent": "body", "mirror_of": None, "is_attachment_unit": True, "topology": "single", "connectivity": 4},
    }
    joints_def: Dict[str, Any] = {
        "j_arm": {"child": "arm", "connectivity": 4, "min_contact_edges": 1},
    }
    layers_def: List[Dict[str, Any]] = [
        {"id": "body_l", "name": "Body", "z": 10, "visible": True, "opacity": 255},
        {"id": "front_l", "name": "Front Arms", "z": 30, "visible": True, "opacity": 255},
    ]
    segments_def: Dict[str, Any] = {
        "seg_body": {"part": "body", "layer": "body_l", "mirror_segment": None},
        "seg_arm": {"part": "arm", "layer": "front_l", "mirror_segment": None},
    }

    if include_invisible:
        parts_def["ref_marker"] = {
            "parent": "body",
            "mirror_of": None,
            "is_attachment_unit": False,
            "topology": "single",
            "connectivity": 8,
        }
        joints_def["j_ref"] = {"child": "ref_marker", "connectivity": 8, "min_contact_edges": 1}
        layers_def.insert(0, {"id": "guide_inv", "name": "Hidden Guide", "z": 5, "visible": False, "opacity": 255})
        segments_def["seg_ref"] = {"part": "ref_marker", "layer": "guide_inv", "mirror_segment": None}

    _write_grid(ws / "master.pgrid", c)
    from pixelsmith import anatomy as anat_mod

    anat_mod.save_parts_grid(str(ws / "master.parts"), p, list(parts_def.keys()))
    anat_json = {
        "schema": "pixelsmith-anatomy/1",
        "master": "master.pgrid",
        "parts_grid": "master.parts",
        "handedness": "character",
        "groups": {},
        "parts": parts_def,
        "joints": joints_def,
        "overlaps": [],
        "separations": [],
        "occlusions": [],
        "cavities": [],
    }
    (ws / "anatomy.json").write_text(json.dumps(anat_json, indent=2), encoding="utf-8")

    contracts: List[dict] = []
    if include_underpaint:
        up_grid = np.full((6, 6), -1, dtype=np.int16)
        up_grid[2, 3] = 2  # hidden body underpaint pixel under arm's (3, 2)
        _write_grid(ws / "up_body.pgrid", up_grid)
        up_mask = np.zeros((6, 6), dtype=bool)
        up_mask[2, 3] = True
        layers_mod.save_mask_grid(str(ws / "up_body.mask"), up_mask)
        contracts.append(
            {
                "layer": "body_l",
                "segment": "seg_body",
                "underpaint_grid": "up_body.pgrid",
                "allowed_occluders": ["seg_arm"],
                "expected_coverage_mask": "up_body.mask",
            }
        )

    layers_mod.save_segments_grid(str(ws / "master.segments"), s, list(segments_def.keys()))
    lay_json = {
        "schema": "pixelsmith-layers/1",
        "anatomy": "anatomy.json",
        "flip_x_policy": "forbidden",
        "segments_grid": "master.segments",
        "layers": layers_def,
        "segments": segments_def,
        "underpaint_contracts": contracts,
    }
    (ws / "layers.json").write_text(json.dumps(lay_json, indent=2), encoding="utf-8")

    (ws / "f1.patch").write_text("move_part arm by 1,0 --self-only\n", encoding="utf-8")
    (ws / "f2.patch").write_text("move_part arm by -1,0 --self-only\n", encoding="utf-8")
    frames = [
        {"id": "f0", "base": "master", "duration_ms": 140, "kind": "key", "events": []},
        {"id": "f1", "base": "f0", "patch": "f1.patch", "duration_ms": 90, "kind": "inbetween", "events": ["reach"]},
        {"id": "f2", "base": "f1", "patch": "f2.patch", "duration_ms": 130, "kind": "key", "events": []},
    ]
    if include_invisible:
        (ws / "f1.patch").write_text(
            "layer guide_inv\nown ref_marker\nset 2,2 3\nmove_part arm by 1,0 --self-only\n",
            encoding="utf-8",
        )
    sp = {
        "name": "sample_clip",
        "master": "master.pgrid",
        "anatomy": "anatomy.json",
        "layers": "layers.json",
        "loop": loop,
        "pivot": pivot,
        "direction": direction,
        "ppu": 16,
        "style": "sketch",
        "frames": frames,
    }
    sp_path = ws / "spec.json"
    sp_path.write_text(json.dumps(sp, indent=2), encoding="utf-8")
    return ws, sp_path


def _png_bytes(rgba: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgba.astype(np.uint8), "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def _create_symlink_or_skip(link: Path, target: Path, *, dir_target: bool = False) -> None:
    try:
        os.symlink(str(target), str(link), target_is_directory=dir_target)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"OS symlink creation unavailable in current privilege context: {exc}")


# ---------------------------------------------------------------------------
# Deterministic In-Memory POSIX os/dir_fd Simulator for MIN-03 & R55-19b..j
# ---------------------------------------------------------------------------


class _FakeNode:
    def __init__(self, ino: int, kind: str, *, payload: bytes = b"", link_target: str = "") -> None:
        self.ino = ino
        self.kind = kind  # "dir" | "reg" | "lnk"
        self.payload = payload
        self.link_target = link_target
        self.children: Dict[str, "_FakeNode"] = {}
        self.mode = (
            (stat.S_IFDIR | 0o755)
            if kind == "dir"
            else ((stat.S_IFREG | 0o644) if kind == "reg" else (stat.S_IFLNK | 0o777))
        )


class _StatRes:
    def __init__(self, node: _FakeNode) -> None:
        self.st_dev = 1
        self.st_ino = node.ino
        self.st_mode = node.mode
        self.st_size = len(node.payload)


class FakePosixOS:
    """Strict POSIX dir_fd/openat/renameat simulator verifying MIN-03 and R55-19 races."""

    name = "posix"
    fspath = staticmethod(os.fspath)
    getpid = staticmethod(os.getpid)
    O_RDONLY = 0x0001
    O_WRONLY = 0x0002
    O_CREAT = 0x0100
    O_EXCL = 0x0200
    O_DIRECTORY = 0x1000
    O_NOFOLLOW = 0x2000
    O_CLOEXEC = 0x4000

    def __init__(self, *, advertise_rename: bool = True, advertise_replace: bool = False) -> None:
        self._next_ino = 100
        self.root = _FakeNode(2, "dir")
        self._fds: Dict[int, Dict[str, Any]] = {}
        self._next_fd = 10
        self.rename_calls: List[Tuple[str, str, Optional[int], Optional[int]]] = []
        self.replace_calls: List[Tuple[Any, Any]] = []
        self.fail_on_write_count: Optional[int] = None
        self.fail_on_rename_count: Optional[int] = None
        self._write_ops = 0
        self._rename_ops = 0
        self.supports_dir_fd = {self.open, self.mkdir, self.stat, self.unlink}
        if advertise_rename:
            self.supports_dir_fd.add(self.rename)
        if advertise_replace:
            self.supports_dir_fd.add(self.replace)

    def _new_ino(self) -> int:
        self._next_ino += 1
        return self._next_ino

    def add_dir(self, abs_path: str) -> _FakeNode:
        cur = self.root
        for seg in [p for p in abs_path.strip("/").split("/") if p]:
            if seg not in cur.children:
                cur.children[seg] = _FakeNode(self._new_ino(), "dir")
            cur = cur.children[seg]
            if cur.kind != "dir":
                raise NotADirectoryError(abs_path)
        return cur

    def add_symlink(self, abs_path: str, target: str) -> _FakeNode:
        parts = [p for p in abs_path.strip("/").split("/") if p]
        parent = self.add_dir("/" + "/".join(parts[:-1])) if len(parts) > 1 else self.root
        node = _FakeNode(self._new_ino(), "lnk", link_target=target)
        parent.children[parts[-1]] = node
        return node

    def add_file(self, abs_path: str, payload: bytes = b"outside") -> _FakeNode:
        parts = [p for p in abs_path.strip("/").split("/") if p]
        parent = self.add_dir("/" + "/".join(parts[:-1])) if len(parts) > 1 else self.root
        node = _FakeNode(self._new_ino(), "reg", payload=payload)
        parent.children[parts[-1]] = node
        return node

    def _resolve_dir_fd(self, dir_fd: Optional[int]) -> _FakeNode:
        if dir_fd is None:
            return self.root
        if dir_fd not in self._fds:
            raise OSError(errno.EBADF, "bad file descriptor")
        node = self._fds[dir_fd]["node"]
        if node.kind != "dir":
            raise NotADirectoryError(errno.ENOTDIR, "not a dir fd")
        return node

    def _lookup(self, path: str, dir_fd: Optional[int], follow_final: bool = True) -> Tuple[_FakeNode, str, _FakeNode]:
        if dir_fd is None:
            if not path.startswith("/"):
                raise OSError(errno.ENOENT, "expected absolute path")
            cur = self.root
            segs = [s for s in path.strip("/").split("/") if s]
            if not segs:
                return self.root, "", self.root
        else:
            cur = self._resolve_dir_fd(dir_fd)
            segs = [path] if path and "/" not in path else [s for s in path.split("/") if s]
        for seg in segs[:-1]:
            if seg not in cur.children:
                raise FileNotFoundError(errno.ENOENT, f"missing {seg}")
            nxt = cur.children[seg]
            if nxt.kind == "lnk":
                if follow_final:
                    nxt = self._deref(nxt)
                else:
                    raise OSError(errno.ELOOP, "symlink in intermediate path")
            if nxt.kind != "dir":
                raise NotADirectoryError(errno.ENOTDIR, "not dir")
            cur = nxt
        leaf_name = segs[-1]
        if leaf_name not in cur.children:
            raise FileNotFoundError(errno.ENOENT, f"missing {leaf_name}")
        return cur, leaf_name, cur.children[leaf_name]

    def _deref(self, node: _FakeNode) -> _FakeNode:
        tgt = node.link_target
        abs_t = tgt if tgt.startswith("/") else "/" + tgt
        _, _, target = self._lookup(abs_t, None, follow_final=True)
        return target

    def lstat(self, path: str) -> _StatRes:
        _, _, node = self._lookup(path, None, follow_final=False)
        return _StatRes(node)

    def readlink(self, path: str) -> str:
        _, _, node = self._lookup(path, None, follow_final=False)
        if node.kind != "lnk":
            raise OSError(errno.EINVAL, "not a symlink")
        return node.link_target

    def stat(self, path: str, *, dir_fd: Optional[int] = None, follow_symlinks: bool = True) -> _StatRes:
        _, _, node = self._lookup(path, dir_fd, follow_final=follow_symlinks)
        if follow_symlinks and node.kind == "lnk":
            node = self._deref(node)
        return _StatRes(node)

    def mkdir(self, path: str, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> None:
        parent = self._resolve_dir_fd(dir_fd)
        if path in parent.children:
            raise FileExistsError(errno.EEXIST, path)
        parent.children[path] = _FakeNode(self._new_ino(), "dir")

    def open(self, path: str, flags: int, mode: int = 0o777, *, dir_fd: Optional[int] = None) -> int:
        if dir_fd is None and path == "/":
            node = self.root
            fd = self._next_fd
            self._next_fd += 1
            self._fds[fd] = {"node": node, "pos": 0, "writable": False}
            return fd

        parent = self._resolve_dir_fd(dir_fd)
        if flags & self.O_CREAT:
            if path in parent.children:
                if flags & self.O_EXCL:
                    raise FileExistsError(errno.EEXIST, path)
                node = parent.children[path]
                if node.kind == "lnk" and (flags & self.O_NOFOLLOW):
                    raise OSError(errno.ELOOP, "symlink O_NOFOLLOW")
            else:
                node = _FakeNode(self._new_ino(), "reg", payload=b"")
                parent.children[path] = node
            writable = True
        else:
            if path not in parent.children:
                raise FileNotFoundError(errno.ENOENT, path)
            node = parent.children[path]
            if node.kind == "lnk" and (flags & self.O_NOFOLLOW):
                raise OSError(errno.ELOOP, "symlink O_NOFOLLOW")
            if (flags & self.O_DIRECTORY) and node.kind != "dir":
                raise NotADirectoryError(errno.ENOTDIR, path)
            writable = bool(flags & self.O_WRONLY)

        fd = self._next_fd
        self._next_fd += 1
        self._fds[fd] = {"node": node, "pos": 0, "writable": writable}
        return fd

    def write(self, fd: int, data: bytes) -> int:
        self._write_ops += 1
        if self.fail_on_write_count is not None and self._write_ops == self.fail_on_write_count:
            raise OSError(errno.EIO, "simulated write failure")
        info = self._fds[fd]
        node = info["node"]
        node.payload += bytes(data)
        info["pos"] += len(data)
        return len(data)

    def read(self, fd: int, n: int = -1) -> bytes:
        info = self._fds[fd]
        data = info["node"].payload
        pos = info["pos"]
        out = data[pos:] if n < 0 else data[pos : pos + n]
        info["pos"] += len(out)
        return out

    def fsync(self, fd: int) -> None:
        if fd not in self._fds:
            raise OSError(errno.EBADF, "bad fd")

    def fstat(self, fd: int) -> _StatRes:
        if fd not in self._fds:
            raise OSError(errno.EBADF, "bad fd")
        return _StatRes(self._fds[fd]["node"])

    def close(self, fd: int) -> None:
        if fd not in self._fds:
            raise OSError(errno.EBADF, "bad fd")
        del self._fds[fd]

    def unlink(self, path: str, *, dir_fd: Optional[int] = None) -> None:
        parent = self._resolve_dir_fd(dir_fd)
        if path not in parent.children:
            raise FileNotFoundError(errno.ENOENT, path)
        if parent.children[path].kind == "dir":
            raise IsADirectoryError(errno.EISDIR, path)
        del parent.children[path]

    def rename(self, src: str, dst: str, *, src_dir_fd: Optional[int] = None, dst_dir_fd: Optional[int] = None) -> None:
        self._rename_ops += 1
        if self.fail_on_rename_count is not None and self._rename_ops == self.fail_on_rename_count:
            raise OSError(errno.EIO, "simulated rename failure")
        if src_dir_fd is None or dst_dir_fd is None:
            raise AssertionError("MIN-03 requires pinned src_dir_fd and dst_dir_fd on POSIX rename")
        sp = self._resolve_dir_fd(src_dir_fd)
        dp = self._resolve_dir_fd(dst_dir_fd)
        if src not in sp.children:
            raise FileNotFoundError(errno.ENOENT, src)
        if dst in dp.children and dp.children[dst].kind == "dir":
            raise IsADirectoryError(errno.EISDIR, dst)
        self.rename_calls.append((src, dst, src_dir_fd, dst_dir_fd))
        # Replaces directory entry only (never dereferences symlink dst)
        dp.children[dst] = sp.children.pop(src)

    def replace(self, src: Any, dst: Any) -> None:
        self.replace_calls.append((src, dst))
        raise AssertionError("os.replace MUST NOT be used on POSIX!")

    def abspath(self, p: Any) -> str:
        s = os.fspath(p)
        import posixpath

        return posixpath.normpath(s if s.startswith("/") else "/" + s)

    @property
    def open_fds(self) -> Set[int]:
        return set(self._fds.keys())

    def get_bytes(self, abs_path: str) -> bytes:
        _, _, node = self._lookup(abs_path, None, follow_final=False)
        assert node.kind == "reg"
        return node.payload


# ---------------------------------------------------------------------------
# 1. Manifest Schema, Closed Rejection, Types & Determinism Tests
# ---------------------------------------------------------------------------


def test_m3_manifest_schema_valid_variants_and_determinism(tmp_path):
    _, sp_bot = _make_layered_ws(tmp_path, "bot", include_invisible=True, pivot="bottom", direction="forward", loop=True)
    out1 = tmp_path / "out_bot_1"
    out2 = tmp_path / "out_bot_2"
    r1 = anim_mod.build(str(sp_bot), str(out1), strict_or_noop=None) if False else anim_mod.build(str(sp_bot), str(out1))
    anim_mod.build(str(sp_bot), str(out2))

    raw1 = (out1 / "manifest.json").read_bytes()
    raw2 = (out2 / "manifest.json").read_bytes()
    assert raw1 == raw2
    assert r1["files"]["manifest"] == str(out1 / "manifest.json")
    assert r1["files"]["layers_dir"] == str(out1 / "layers")

    m = json.loads(raw1.decode("utf-8"))
    assert m["schema"] == "pixelsmith-layer-manifest/1"
    assert m["app"] == "pixelsmith"
    assert m["size"] == {"w": 6, "h": 6}
    assert m["ppu"] == 16
    assert m["loop"] is True
    assert m["pivot"] == "bottom"
    assert m["pivot_norm_unity"] == [0.5, 0.0]
    assert m["direction"] == "forward"
    assert [l["id"] for l in m["layers"]] == ["guide_inv", "body_l", "front_l"]
    assert [l["z"] for l in m["layers"]] == sorted(l["z"] for l in m["layers"])
    assert len(m["frames"]) == 3
    assert m["frames"][1]["events"] == ["reach"]
    for i, fr in enumerate(m["frames"]):
        assert fr["index"] == i
        assert fr["flattened_png"] == f"frames/sample_clip_{i:02d}.png"
        assert fr["layer_pngs"] == {
            "guide_inv": f"layers/guide_inv/frame_{i:03d}.png",
            "body_l": f"layers/body_l/frame_{i:03d}.png",
            "front_l": f"layers/front_l/frame_{i:03d}.png",
        }

    # Center pivot & pingpong direction
    _, sp_ctr = _make_layered_ws(tmp_path, "ctr", pivot="center", direction="pingpong", loop=False)
    out_ctr = tmp_path / "out_ctr"
    anim_mod.build(str(sp_ctr), str(out_ctr))
    mc = json.loads((out_ctr / "manifest.json").read_text(encoding="utf-8"))
    assert mc["pivot"] == "center" and mc["pivot_norm_unity"] == [0.5, 0.5]
    assert mc["direction"] == "pingpong" and mc["loop"] is False

    # Validate without optional pivot_norm_unity
    mc_no_opt = dict(mc)
    del mc_no_opt["pivot_norm_unity"]
    export_layers.validate_manifest_dict(mc_no_opt)


def test_m3_manifest_negative_validation_closed_types_and_paths(tmp_path):
    _, sp = _make_layered_ws(tmp_path, "neg_manifest")
    out = tmp_path / "out_neg"
    anim_mod.build(str(sp), str(out))
    base_m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    def _expect(mut_fn, expected_code: str) -> None:
        obj = json.loads(json.dumps(base_m))
        mut_fn(obj)
        with pytest.raises(SpecError) as ei:
            export_layers.validate_manifest_dict(obj)
        assert ei.value.code == expected_code

    # Closed schema unknown fields
    _expect(lambda o: o.update({"extra": 1}), "unknown-schema-field")
    _expect(lambda o: o["size"].update({"depth": 1}), "unknown-schema-field")
    _expect(lambda o: o["layers"][0].update({"blend": "normal"}), "unknown-schema-field")
    _expect(lambda o: o["frames"][0].update({"extra": "x"}), "unknown-schema-field")

    # Approval fields forbidden recursively
    _expect(lambda o: o.update({"approved": True}), "ai-approval-field-forbidden")
    _expect(lambda o: o["frames"][1].update({"approval_note": "ok"}), "ai-approval-field-forbidden")

    # Reject bool masquerading as int/float + wrong types
    _expect(lambda o: o["size"].update({"w": True}), "invalid-field-type")
    _expect(lambda o: o["size"].update({"h": False}), "invalid-field-type")
    _expect(lambda o: o.update({"ppu": True}), "invalid-field-type")
    _expect(lambda o: o["layers"][0].update({"z": True}), "invalid-field-type")
    _expect(lambda o: o["layers"][0].update({"opacity": True}), "invalid-field-type")
    _expect(lambda o: o["frames"][0].update({"index": False}), "invalid-field-type")
    _expect(lambda o: o["frames"][0].update({"duration_ms": True}), "invalid-field-type")
    _expect(lambda o: o.update({"pivot_norm_unity": [True, 0.0]}), "invalid-field-type")
    _expect(lambda o: o.update({"loop": 1}), "invalid-field-type")
    _expect(lambda o: o.update({"pivot": [0.5, 0.0]}), "invalid-field-type")

    # Invalid layer ordering, duplicate z, opacity, direction, pivot, palette
    _expect(lambda o: o["layers"][1].update({"z": o["layers"][0]["z"]}), "duplicate-layer-z")
    _expect(lambda o: o.update({"layers": list(reversed(o["layers"]))}), "invalid-spec-field")
    _expect(lambda o: o["layers"][0].update({"opacity": 128}), "unsupported-layer-opacity")
    _expect(lambda o: o.update({"direction": "reverse"}), "invalid-spec-field")
    _expect(lambda o: o.update({"pivot": "top"}), "invalid-spec-field")
    _expect(lambda o: o.update({"pivot_norm_unity": [0.5, 0.5]}), "invalid-spec-field")
    _expect(lambda o: o.update({"palette": ["#gggggg"]}), "invalid-spec-field")

    # Invalid frame ordering, missing layer_pngs, kind, paths
    _expect(lambda o: o["frames"][1].update({"index": 2}), "invalid-spec-field")
    _expect(lambda o: o["frames"][0].update({"kind": "inbetween"}), "invalid-spec-field")
    _expect(lambda o: o["frames"][0]["layer_pngs"].pop("body_l"), "invalid-spec-field")
    _expect(lambda o: o["frames"][0].update({"flattened_png": "/abs/x.png"}), "invalid-relative-path")
    _expect(lambda o: o["frames"][0].update({"flattened_png": "C:/abs/x.png"}), "invalid-relative-path")
    _expect(lambda o: o["frames"][0].update({"flattened_png": "../escape.png"}), "invalid-relative-path")
    _expect(lambda o: o["frames"][0]["layer_pngs"].update({"body_l": "layers/../../x.png"}), "invalid-relative-path")
    _expect(lambda o: o["frames"][0]["layer_pngs"].update({"body_l": "layers\\body_l\\frame_000.png"}), "invalid-relative-path")

    # Standalone missing file & wrong PNG dimension checks
    bad_dir_missing = tmp_path / "out_missing"
    anim_mod.build(str(sp), str(bad_dir_missing))
    (bad_dir_missing / "layers" / "body_l" / "frame_001.png").unlink()
    with pytest.raises(SpecError) as ei_miss:
        export_layers.verify_standalone_manifest(bad_dir_missing / "manifest.json", workspace_root=bad_dir_missing)
    assert ei_miss.value.code == "missing-referenced-file"

    bad_dir_dim = tmp_path / "out_dim"
    anim_mod.build(str(sp), str(bad_dir_dim))
    Image.new("RGBA", (7, 6), (0, 0, 0, 0)).save(bad_dir_dim / "layers" / "body_l" / "frame_000.png")
    with pytest.raises(SpecError) as ei_dim:
        export_layers.verify_standalone_manifest(bad_dir_dim / "manifest.json", workspace_root=bad_dir_dim)
    assert ei_dim.value.code == "grid-dimension-mismatch"


# ---------------------------------------------------------------------------
# 2. Image Output, Alpha, Underpaint & Multi-Frame Exact RGBA Equivalence
# ---------------------------------------------------------------------------


def test_m3_rgba_composite_equivalence_alpha_invisible_and_underpaint(tmp_path):
    _, sp = _make_layered_ws(tmp_path, "under", include_invisible=True, include_underpaint=True)
    out = tmp_path / "out_under"
    anim_mod.build(str(sp), str(out))

    # Invisible layer PNG is exported with frame_001's painted pixel at (2,2), yet absent from composite
    inv_f1 = np.asarray(Image.open(out / "layers" / "guide_inv" / "frame_001.png").convert("RGBA"))
    assert tuple(inv_f1[2, 2].tolist()) == (*PALETTE[3], 255)
    assert tuple(inv_f1[5, 5].tolist()) == (0, 0, 0, 0)

    # Underpainted pixel (3, 2) on body_l uses PALETTE[2] at f0 & f1 (occluded by arm at f0, revealed at f1)
    body_f0 = np.asarray(Image.open(out / "layers" / "body_l" / "frame_000.png").convert("RGBA"))
    flat_f0 = np.asarray(Image.open(out / "frames" / "sample_clip_00.png").convert("RGBA"))
    flat_f1 = np.asarray(Image.open(out / "frames" / "sample_clip_01.png").convert("RGBA"))
    assert tuple(body_f0[2, 3].tolist()) == (*PALETTE[2], 255)
    assert tuple(flat_f0[2, 3].tolist()) == (*PALETTE[1], 255)  # occluded by front_l at f0
    assert tuple(flat_f1[2, 3].tolist()) == (*PALETTE[2], 255)  # revealed when arm moves at f1

    # Negative composite checks MUST inspect EVERY frame >= 1 (including alpha and transparent RGB!)
    layers_meta = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["layers"]
    flat2_arr = np.asarray(Image.open(out / "frames" / "sample_clip_02.png").convert("RGBA")).copy()
    l2_bytes = {
        lid: (out / "layers" / lid / "frame_002.png").read_bytes()
        for lid in ("guide_inv", "body_l", "front_l")
    }
    # 0 diff baseline on frame 2 passes
    export_layers.verify_frame_rgba_equivalence(6, 6, layers_meta, _png_bytes(flat2_arr), l2_bytes, frame_index=2)

    # (a) 1-unit RGB channel difference on Frame 2 fails
    bad_rgb = flat2_arr.copy()
    bad_rgb[2, 1, 0] = int(bad_rgb[2, 1, 0]) ^ 1
    with pytest.raises(SpecError):
        export_layers.verify_frame_rgba_equivalence(6, 6, layers_meta, _png_bytes(bad_rgb), l2_bytes, frame_index=2)

    # (b) 1-unit Alpha channel difference (254 vs 255) on Frame 2 fails
    bad_alpha = flat2_arr.copy()
    bad_alpha[2, 1, 3] = 254
    with pytest.raises(SpecError):
        export_layers.verify_frame_rgba_equivalence(6, 6, layers_meta, _png_bytes(bad_alpha), l2_bytes, frame_index=2)

    # (c) Non-zero RGB on alpha=0 transparent pixel fails
    bad_trans = flat2_arr.copy()
    bad_trans[0, 0] = (5, 0, 0, 0)
    with pytest.raises(SpecError):
        export_layers.verify_frame_rgba_equivalence(6, 6, layers_meta, _png_bytes(bad_trans), l2_bytes, frame_index=2)


# ---------------------------------------------------------------------------
# 3. Isolated Export Root Security & Standalone Manifest Boundary (R55-15 / R55-19)
# ---------------------------------------------------------------------------


def test_m3_isolated_export_root_security_and_standalone_manifest(tmp_path, monkeypatch, capsys):
    _, sp = _make_layered_ws(tmp_path, "sec_ws")

    # R55-15a / R55-19a: normal external output directory outside repo succeeds
    ext_out = tmp_path / "external_m3_out"
    res = anim_mod.build(str(sp), str(ext_out))
    assert (ext_out / "manifest.json").exists()
    assert res["files"]["manifest"] == str(ext_out / "manifest.json")

    # R55-15c: standalone manifest check outside repo fails closed without --workspace-root
    with pytest.raises(SpecError) as ei_untrusted:
        export_layers.verify_standalone_manifest(ext_out / "manifest.json")
    assert ei_untrusted.value.code == "untrusted-workspace-root"
    assert cli.main(["layers", "check-manifest", str(ext_out / "manifest.json")]) == 2
    assert "untrusted-workspace-root" in capsys.readouterr().err

    # Same standalone manifest check WITH --workspace-root succeeds
    rep = export_layers.verify_standalone_manifest(ext_out / "manifest.json", workspace_root=ext_out)
    assert rep["rgba_diff_px"] == 0 and rep["frames"] == 3
    assert cli.main(["layers", "check-manifest", str(ext_out / "manifest.json"), "--workspace-root", str(ext_out)]) == 0
    assert "rgba diff=0px" in capsys.readouterr().out

    # R55-19k: filesystem / drive root rejected before write
    root_anchor = Path(Path(tmp_path).anchor)
    with pytest.raises(SpecError) as ei_root:
        with export_layers.open_isolated_export_session(root_anchor):
            pass
    assert ei_root.value.code == "untrusted-workspace-root"

    outside = tmp_path / "outside_secret"
    outside.mkdir()
    (outside / "keep.txt").write_text("do_not_touch", encoding="utf-8")

    if os.name == "nt":
        # Windows fallback (_WindowsValidatedExportSession) R55-19m: deterministic mocked is_symlink & isjunction
        mocked_parent = tmp_path / "mocked_parent"
        mocked_parent.mkdir()
        mocked_target = mocked_parent / "ps_m3"
        orig_is_sym = Path.is_symlink

        def _fake_is_symlink(self: Path) -> bool:
            if self.name == "mocked_parent":
                return True
            return orig_is_sym(self)

        monkeypatch.setattr(Path, "is_symlink", _fake_is_symlink)
        with pytest.raises(SpecError) as ei_mock_sess:
            with export_layers.open_isolated_export_session(mocked_target):
                pass
        assert ei_mock_sess.value.code == "path-escapes-trusted-root"
        with pytest.raises(SpecError) as ei_mock:
            anim_mod.build(str(sp), str(mocked_target))
        assert ei_mock.value.code == "path-escapes-trusted-root"
        assert not mocked_target.exists()
        monkeypatch.undo()

        mocked_junc_root = tmp_path / "mocked_junc_a"
        mocked_junc_mid = mocked_junc_root / "mocked_junc_mid"
        mocked_junc_mid.mkdir(parents=True)
        mocked_junc_target = mocked_junc_mid / "b" / "ps_m3"
        orig_is_junc = os.path.isjunction

        def _fake_is_junction(p: Any) -> bool:
            if Path(p).name == "mocked_junc_mid":
                return True
            return orig_is_junc(p)

        monkeypatch.setattr(os.path, "isjunction", _fake_is_junction)
        with pytest.raises(SpecError) as ei_mj:
            with export_layers.open_isolated_export_session(mocked_junc_target):
                pass
        assert ei_mj.value.code == "path-escapes-trusted-root"
        assert not (mocked_junc_mid / "b").exists()
        monkeypatch.undo()

        # Windows NTFS junction attack (R55-19l) on leaf, nested ancestor, and subdirectory
        junc_leaf = tmp_path / "junc_out"
        mk = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junc_leaf), str(outside)],
            capture_output=True,
            text=True,
        )
        if mk.returncode == 0:
            with pytest.raises(SpecError) as ei_j:
                anim_mod.build(str(sp), str(junc_leaf))
            assert ei_j.value.code == "path-escapes-trusted-root"
            assert not (outside / "manifest.json").exists()

            junc_nest_a = tmp_path / "junc_nest_a"
            junc_nest_a.mkdir()
            junc_mid = junc_nest_a / "evil_mid"
            mk_nest = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junc_mid), str(outside)],
                capture_output=True,
                text=True,
            )
            if mk_nest.returncode == 0:
                with pytest.raises(SpecError) as ei_jn:
                    with export_layers.open_isolated_export_session(junc_mid / "sub" / "ps_m3"):
                        pass
                assert ei_jn.value.code == "path-escapes-trusted-root"
                assert not (outside / "sub").exists()

            # Pre-existing junction at layers subdir
            junc_holder = tmp_path / "junc_holder"
            (junc_holder / "layers").mkdir(parents=True)
            junc_sub = junc_holder / "layers" / "body_l"
            mk2 = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junc_sub), str(outside)],
                capture_output=True,
                text=True,
            )
            if mk2.returncode == 0:
                with pytest.raises(SpecError) as ei_j2:
                    anim_mod.build(str(sp), str(junc_holder))
                assert ei_j2.value.code == "path-escapes-trusted-root"
                assert not (outside / "frame_000.png").exists()
    else:
        # POSIX (_PosixPinnedExportSession): enforce rejection via kernel O_NOFOLLOW + real symlinks
        posix_sym_leaf = tmp_path / "posix_sym_leaf"
        os.symlink(str(outside), str(posix_sym_leaf))
        with pytest.raises(SpecError) as ei_pl_sess:
            with export_layers.open_isolated_export_session(posix_sym_leaf):
                pass
        assert ei_pl_sess.value.code == "path-escapes-trusted-root"
        with pytest.raises(SpecError) as ei_pl_build:
            anim_mod.build(str(sp), str(posix_sym_leaf))
        assert ei_pl_build.value.code == "path-escapes-trusted-root"
        assert not (outside / "manifest.json").exists()

        posix_sym_parent = tmp_path / "posix_sym_parent"
        os.symlink(str(outside), str(posix_sym_parent))
        parent_target = posix_sym_parent / "ps_m3"
        with pytest.raises(SpecError) as ei_pp_sess:
            with export_layers.open_isolated_export_session(parent_target):
                pass
        assert ei_pp_sess.value.code == "path-escapes-trusted-root"
        with pytest.raises(SpecError) as ei_pp_build:
            anim_mod.build(str(sp), str(parent_target))
        assert ei_pp_build.value.code == "path-escapes-trusted-root"
        assert not (outside / "ps_m3").exists()

        posix_nest_a = tmp_path / "posix_nest_a"
        posix_nest_a.mkdir()
        posix_evil_mid = posix_nest_a / "evil_mid"
        os.symlink(str(outside), str(posix_evil_mid))
        nested_target = posix_evil_mid / "nest_b" / "ps_m3"
        with pytest.raises(SpecError) as ei_pn_sess:
            with export_layers.open_isolated_export_session(nested_target):
                pass
        assert ei_pn_sess.value.code == "path-escapes-trusted-root"
        with pytest.raises(SpecError) as ei_pn_build:
            anim_mod.build(str(sp), str(nested_target))
        assert ei_pn_build.value.code == "path-escapes-trusted-root"
        assert not (outside / "nest_b").exists()

        posix_broken_anc = tmp_path / "posix_broken_anc"
        os.symlink(str(tmp_path / "does_not_exist_outside"), str(posix_broken_anc))
        broken_target = posix_broken_anc / "ps_m3"
        with pytest.raises(SpecError) as ei_pb_sess:
            with export_layers.open_isolated_export_session(broken_target):
                pass
        assert ei_pb_sess.value.code == "path-escapes-trusted-root"
        with pytest.raises(SpecError) as ei_pb_build:
            anim_mod.build(str(sp), str(broken_target))
        assert ei_pb_build.value.code == "path-escapes-trusted-root"

    assert (outside / "keep.txt").read_text(encoding="utf-8") == "do_not_touch"


def test_m3_real_os_symlink_blocking(tmp_path):
    """OS-level symlink checks (runs on POSIX or Windows with Developer Mode / symlink privilege)."""
    _, sp = _make_layered_ws(tmp_path, "sym_ws")
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    (outside / "keep.txt").write_text("do_not_touch", encoding="utf-8")

    sym_leaf = tmp_path / "sym_leaf"
    _create_symlink_or_skip(sym_leaf, outside, dir_target=True)
    with pytest.raises(SpecError) as ei_sl:
        anim_mod.build(str(sp), str(sym_leaf))
    assert ei_sl.value.code == "path-escapes-trusted-root"
    assert not (outside / "manifest.json").exists()

    sym_parent = tmp_path / "sym_parent"
    _create_symlink_or_skip(sym_parent, outside, dir_target=True)
    parent_target = sym_parent / "ps_m3"
    with pytest.raises(SpecError) as ei_sp_sess:
        with export_layers.open_isolated_export_session(parent_target):
            pass
    assert ei_sp_sess.value.code == "path-escapes-trusted-root"
    with pytest.raises(SpecError) as ei_sp_build:
        anim_mod.build(str(sp), str(parent_target))
    assert ei_sp_build.value.code == "path-escapes-trusted-root"
    assert not (outside / "ps_m3").exists()

    nest_a = tmp_path / "nest_a"
    nest_a.mkdir()
    evil_mid = nest_a / "evil_mid"
    _create_symlink_or_skip(evil_mid, outside, dir_target=True)
    nested_target = evil_mid / "nest_b" / "ps_m3"
    with pytest.raises(SpecError) as ei_sn_sess:
        with export_layers.open_isolated_export_session(nested_target):
            pass
    assert ei_sn_sess.value.code == "path-escapes-trusted-root"
    with pytest.raises(SpecError) as ei_sn_build:
        anim_mod.build(str(sp), str(nested_target))
    assert ei_sn_build.value.code == "path-escapes-trusted-root"
    assert not (outside / "nest_b").exists()

    sym_sub_root = tmp_path / "sym_sub_root"
    (sym_sub_root / "layers").mkdir(parents=True)
    _create_symlink_or_skip(sym_sub_root / "layers" / "body_l", outside, dir_target=True)
    with pytest.raises(SpecError) as ei_ss:
        anim_mod.build(str(sp), str(sym_sub_root))
    assert ei_ss.value.code == "path-escapes-trusted-root"

    sym_file_root = tmp_path / "sym_file_root"
    (sym_file_root / "layers" / "body_l").mkdir(parents=True)
    _create_symlink_or_skip(sym_file_root / "layers" / "body_l" / "frame_000.png", outside / "keep.txt", dir_target=False)
    with pytest.raises(SpecError) as ei_sf:
        anim_mod.build(str(sp), str(sym_file_root))
    assert ei_sf.value.code == "path-escapes-trusted-root"
    assert (outside / "keep.txt").read_text(encoding="utf-8") == "do_not_touch"


# ---------------------------------------------------------------------------
# 4. MIN-03 & R55-19b..j POSIX Directory-FD Capability, Rename & Race Tests
# ---------------------------------------------------------------------------


def test_m3_posix_dir_fd_capabilities_atomic_rename_macos_and_races(tmp_path, monkeypatch):
    _, sp = _make_layered_ws(tmp_path, "posix_sim_ws", include_underpaint=True)
    spec = anim_mod.load_spec(str(sp), workspace_root=str(tmp_path / "posix_sim_ws"))
    frames = anim_mod.resolve_frames(spec)

    # (a) Capability gate: fails closed if rename absent from supports_dir_fd; succeeds WITHOUT replace in supports_dir_fd
    bad_os = FakePosixOS(advertise_rename=False, advertise_replace=False)
    bad_os.add_dir("/work")
    monkeypatch.setattr(export_layers, "os", bad_os)
    monkeypatch.setattr(export_layers, "sys", type("Sys", (), {"platform": "linux"})())
    with pytest.raises(SpecError) as ei_cap:
        export_layers.export_layered_outputs(spec, frames, "/work/ps_m3", sheet_meta_bytes=b"{}")
    assert ei_cap.value.code == "untrusted-workspace-root"
    assert bad_os.open_fds == set()
    assert bad_os.replace_calls == []

    # Good POSIX capability check: rename in supports_dir_fd, replace NOT in supports_dir_fd
    good_os = FakePosixOS(advertise_rename=True, advertise_replace=False)
    good_os.add_dir("/work")
    monkeypatch.setattr(export_layers, "os", good_os)
    with export_layers.open_isolated_export_session("/work/ps_m3") as sess:
        sess.write_atomic_bytes((), "manifest.json", json.dumps(export_layers.build_manifest_dict(spec, frames)).encode("utf-8"))
        for i, fr in enumerate(frames):
            sess.write_atomic_bytes(("frames",), f"{spec.name}_{i:02d}.png", _png_bytes(np.asarray(fr.grid.to_image(1))))
            for ld in spec.layers_spec.layers:
                lg = Grid(fr.m2_state.layer_colors[ld.id], fr.grid.palette)
                sess.write_atomic_bytes(("layers", ld.id), f"frame_{i:03d}.png", _png_bytes(np.asarray(lg.to_image(1))))
        ver = sess.verify_isolated_export()
        assert ver["rgba_diff_px"] == 0
    assert good_os.open_fds == set()
    assert good_os.replace_calls == []
    renamed_dsts = {dst for (_src, dst, _sfd, _dfd) in good_os.rename_calls}
    assert {"manifest.json", "sample_clip_00.png", "frame_000.png"} <= renamed_dsts

    # (b) macOS darwin /tmp -> private/tmp & /var -> private/var (R55-19b..e)
    mac_os = FakePosixOS()
    mac_os.add_dir("/private/tmp")
    mac_os.add_dir("/private/var/folders/ab")
    mac_os.add_symlink("/tmp", "private/tmp")
    mac_os.add_symlink("/var", "/private/var")
    mac_os.add_symlink("/private/tmp/evil_link", "/etc")
    mac_os.add_file("/etc/passwd", b"KEEP_SECRET")
    monkeypatch.setattr(export_layers, "os", mac_os)
    monkeypatch.setattr(export_layers, "sys", type("Sys", (), {"platform": "darwin"})())

    with export_layers.open_isolated_export_session("/tmp/ps_m3") as s_tmp:
        s_tmp.write_atomic_bytes((), "probe.txt", b"ok")
    assert mac_os.get_bytes("/private/tmp/ps_m3/probe.txt") == b"ok"
    assert mac_os.open_fds == set()

    with export_layers.open_isolated_export_session("/var/folders/ab/ps_m3") as s_var:
        s_var.write_atomic_bytes((), "probe.txt", b"ok")
    assert mac_os.get_bytes("/private/var/folders/ab/ps_m3/probe.txt") == b"ok"

    for bad_mac in ("/tmp", "/tmp/evil_link/ps_m3"):
        with pytest.raises(SpecError) as ei_mac:
            with export_layers.open_isolated_export_session(bad_mac):
                pass
        assert ei_mac.value.code == "path-escapes-trusted-root"
        assert mac_os.open_fds == set()

    # (c) Race hooks: R55-19h (pre-write symlink & ancestor swap), R55-19i (before re-check), R55-19j (after re-check)
    monkeypatch.setattr(export_layers, "sys", type("Sys", (), {"platform": "linux"})())

    # R55-19h (1): pre-write symlink at destination layer PNG
    pre_os = FakePosixOS()
    pre_os.add_dir("/work/r_h1/layers/body_l")
    pre_os.add_file("/outside/pre.png", b"PRE_SECRET")
    pre_os.add_symlink("/work/r_h1/layers/body_l/frame_000.png", "/outside/pre.png")
    monkeypatch.setattr(export_layers, "os", pre_os)
    with pytest.raises(SpecError) as ei_rh1:
        with export_layers.open_isolated_export_session("/work/r_h1") as s_rh1:
            s_rh1.write_atomic_bytes(("layers", "body_l"), "frame_000.png", b"HACK")
    assert ei_rh1.value.code == "path-escapes-trusted-root"
    assert pre_os.open_fds == set()
    assert pre_os.get_bytes("/outside/pre.png") == b"PRE_SECRET"

    # R55-19h (2): mid-build ancestor directory swapped between initial walk and Step 8 inode verify
    swap_os = FakePosixOS()
    swap_os.add_dir("/work/parent_dir/ps_swap")
    swap_os.add_dir("/evil_work")
    monkeypatch.setattr(export_layers, "os", swap_os)
    with pytest.raises(SpecError) as ei_rh2:
        with export_layers.open_isolated_export_session("/work/parent_dir/ps_swap") as s_rh2:
            manifest_d = export_layers.build_manifest_dict(spec, frames)
            s_rh2.write_atomic_bytes((), "manifest.json", export_layers.serialize_manifest(manifest_d))
            for i, fr in enumerate(frames):
                s_rh2.write_atomic_bytes(("frames",), f"{spec.name}_{i:02d}.png", _png_bytes(np.asarray(fr.grid.to_image(1))))
                for ld in spec.layers_spec.layers:
                    lg = Grid(fr.m2_state.layer_colors[ld.id], fr.grid.palette)
                    s_rh2.write_atomic_bytes(("layers", ld.id), f"frame_{i:03d}.png", _png_bytes(np.asarray(lg.to_image(1))))
            # Swap ancestor 'parent_dir' mid-build after pinned FDs opened
            work_node = swap_os._lookup("/work", None)[2]
            work_node.children["parent_dir"] = _FakeNode(swap_os._new_ino(), "lnk", link_target="/evil_work")
            s_rh2.verify_isolated_export()
    assert ei_rh2.value.code == "path-escapes-trusted-root"
    assert swap_os.open_fds == set()
    assert swap_os._lookup("/evil_work", None)[2].children == {}

    # R55-19i: symlink planted AFTER temp creation, BEFORE final re-check -> rejected & temp unlinked
    race_i_os = FakePosixOS()
    race_i_os.add_dir("/work/r_i")
    race_i_os.add_file("/outside/secret.png", b"UNTOUCHED_SECRET")
    monkeypatch.setattr(export_layers, "os", race_i_os)

    def _plant_before_recheck(dfd: int, dst_name: str) -> None:
        if dst_name == "frame_000.png":
            parent_dir = race_i_os._fds[dfd]["node"]
            parent_dir.children[dst_name] = _FakeNode(race_i_os._new_ino(), "lnk", link_target="/outside/secret.png")

    monkeypatch.setattr(export_layers, "_TEST_HOOK_BEFORE_RECHECK", _plant_before_recheck)
    with pytest.raises(SpecError) as ei_ri:
        with export_layers.open_isolated_export_session("/work/r_i") as s_ri:
            s_ri.write_atomic_bytes(("layers", "body_l"), "frame_000.png", b"NEW_PNG")
    assert ei_ri.value.code == "path-escapes-trusted-root"
    assert race_i_os.open_fds == set()
    assert race_i_os.get_bytes("/outside/secret.png") == b"UNTOUCHED_SECRET"
    assert not any(n.startswith(".ps_tmp_") for n in race_i_os._lookup("/work/r_i/layers/body_l", None)[2].children)
    monkeypatch.setattr(export_layers, "_TEST_HOOK_BEFORE_RECHECK", None)

    # R55-19j: symlink planted AFTER final re-check, BEFORE renameat -> contained replacement; external secret untouched
    race_j_os = FakePosixOS()
    race_j_os.add_dir("/work/r_j")
    race_j_os.add_file("/outside/secret.png", b"UNTOUCHED_SECRET")
    monkeypatch.setattr(export_layers, "os", race_j_os)

    def _plant_after_recheck(dfd: int, dst_name: str) -> None:
        if dst_name == "frame_000.png":
            parent_dir = race_j_os._fds[dfd]["node"]
            parent_dir.children[dst_name] = _FakeNode(race_j_os._new_ino(), "lnk", link_target="/outside/secret.png")

    monkeypatch.setattr(export_layers, "_TEST_HOOK_AFTER_RECHECK", _plant_after_recheck)
    with export_layers.open_isolated_export_session("/work/r_j") as s_rj:
        s_rj.write_atomic_bytes(("layers", "body_l"), "frame_000.png", b"CONTAINED_PNG")
    monkeypatch.setattr(export_layers, "_TEST_HOOK_AFTER_RECHECK", None)
    assert race_j_os.open_fds == set()
    assert race_j_os.get_bytes("/outside/secret.png") == b"UNTOUCHED_SECRET"
    assert race_j_os.get_bytes("/work/r_j/layers/body_l/frame_000.png") == b"CONTAINED_PNG"

    # (d) Mid-write OSError cleans up temp file and closes ALL descriptors
    err_os = FakePosixOS()
    err_os.add_dir("/work/err")
    err_os.fail_on_write_count = 1
    monkeypatch.setattr(export_layers, "os", err_os)
    with pytest.raises(OSError):
        with export_layers.open_isolated_export_session("/work/err") as s_err:
            s_err.write_atomic_bytes((), "manifest.json", b"{}")
    assert err_os.open_fds == set()
    assert not any(n.startswith(".ps_tmp_") for n in err_os._lookup("/work/err", None)[2].children)


@pytest.mark.skipif(os.name != "posix", reason="Real kernel dir_fd/O_NOFOLLOW/renameat test runs on POSIX hosts")
def test_m3_real_posix_kernel_dir_fd_and_symlink_blocking(tmp_path):
    assert {os.open, os.mkdir, os.stat, os.unlink, os.rename} <= os.supports_dir_fd
    _, sp = _make_layered_ws(tmp_path, "real_posix")
    out = tmp_path / "real_posix_out"
    anim_mod.build(str(sp), str(out))
    assert (out / "manifest.json").exists()

    ext_posix_outside = tmp_path / "ext_posix_outside"
    ext_posix_outside.mkdir()

    real_leaf = tmp_path / "real_kernel_leaf"
    os.symlink(str(ext_posix_outside), str(real_leaf))
    with pytest.raises(SpecError) as ei_kl:
        with export_layers.open_isolated_export_session(real_leaf):
            pass
    assert ei_kl.value.code == "path-escapes-trusted-root"

    real_anc_parent = tmp_path / "real_anc_a"
    real_anc_parent.mkdir()
    os.symlink(str(ext_posix_outside), str(real_anc_parent / "evil_mid"))
    with pytest.raises(SpecError) as ei_kn:
        with export_layers.open_isolated_export_session(real_anc_parent / "evil_mid" / "sub" / "out"):
            pass
    assert ei_kn.value.code == "path-escapes-trusted-root"
    assert list(ext_posix_outside.iterdir()) == []


# ---------------------------------------------------------------------------
# 5. Tree Enemy M3 Integration & Legacy / M1 Backward Compatibility
# ---------------------------------------------------------------------------


def test_m3_tree_enemy_layered_export_and_hide_layer_compatibility(tmp_path):
    out_m3 = tmp_path / "tree_m3"
    r = anim_mod.build(
        str(TREE / "anims" / "claw_reach_layered" / "spec.json"),
        str(out_m3),
        require_lock=True,
    )
    assert r["frames"] == 6
    assert (out_m3 / "manifest.json").exists()
    assert (out_m3 / "claw_reach_layered.png").exists()
    assert (out_m3 / "claw_reach_layered.json").exists()
    assert (out_m3 / "claw_reach_layered.gif").exists()
    assert (out_m3 / "claw_reach_layered_contact.png").exists()
    assert (out_m3 / "claw_reach_layered_diff.png").exists()

    manifest = json.loads((out_m3 / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "pixelsmith-layer-manifest/1"
    assert [l["id"] for l in manifest["layers"]] == [
        "back_roots",
        "back_limbs",
        "body",
        "front_arms",
        "front_details",
    ]
    assert len(manifest["frames"]) == 6

    # Check underpainting preservation on body layer across frames using expected masks
    trunk_mask = layers_mod.load_mask_grid(str(TREE / "underpaint" / "body_trunk_expected.mask"))
    root_mask = layers_mod.load_mask_grid(str(TREE / "underpaint" / "body_root_right_expected.mask"))
    for i in range(6):
        body_im = Image.open(out_m3 / "layers" / "body" / f"frame_{i:03d}.png").convert("RGBA")
        assert body_im.size == (128, 128)
        body_arr = np.asarray(body_im)
        assert bool((body_arr[trunk_mask, 3] == 255).all())
        assert bool((body_arr[root_mask, 3] == 255).all())

    # Standalone manifest verification succeeds strictly with explicit workspace_root
    ver = export_layers.verify_standalone_manifest(out_m3 / "manifest.json", workspace_root=out_m3)
    assert ver["rgba_diff_px"] == 0 and ver["frames"] == 6

    # --hide-layer front_arms remains intact alongside M3 export
    out_hid = tmp_path / "tree_m3_hidden"
    rh = anim_mod.build(
        str(TREE / "anims" / "claw_reach_layered" / "spec.json"),
        str(out_hid),
        require_lock=True,
        hide_layers=["front_arms"],
    )
    assert rh["replay_findings"] == []
    assert Path(rh["hidden_out_dir"]).exists()
    assert (Path(rh["hidden_out_dir"]) / "frames" / "claw_reach_layered_00.png").exists()


def test_m3_legacy_and_m1_flat_builds_remain_unchanged(tmp_path):
    # Legacy slime build: no manifest.json, no layers/
    out_legacy = tmp_path / "slime_out"
    anim_mod.build(str(SLIME / "anims" / "idle" / "spec.json"), str(out_legacy))
    assert not (out_legacy / "manifest.json").exists()
    assert not (out_legacy / "layers").exists()
    assert (out_legacy / "slime_idle.png").exists()

    # M1 flat build: no manifest.json, no layers/
    out_m1 = tmp_path / "tree_m1"
    anim_mod.build(str(TREE / "anims" / "claw_reach" / "spec.json"), str(out_m1), require_lock=True)
    assert not (out_m1 / "manifest.json").exists()
    assert not (out_m1 / "layers").exists()
    assert (out_m1 / "claw_reach.png").exists()
