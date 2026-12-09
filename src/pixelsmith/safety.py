"""Local File Reliability, Input Bounds, Safe Filename Sanitization & Same-Volume Staged Publication.

Scoped proportionately to Pixelsmith's local single-user Skill workflow (OD-D / ED-02):
  - Bounded streaming zlib decompression (defeats corrupted/zip-bomb `.aseprite` cels).
  - Canvas, frame-count, and file-size guards before large raster allocations.
  - Cross-platform filename sanitization blocking Windows reserved device names & collisions.
  - Same-volume whole-package staging (`<out_dir.parent>/.ps_stage_*`) with:
      * `SINGLE_RENAME_FIRST_PUBLISH` when destination is absent;
      * Honest `BEST_EFFORT_ROLLBACK_SWAP` + `.ps_backup_*` recovery when replacing an
        existing non-empty directory on Windows (never claiming strict atomic directory
        replacement on Windows NTFS where `os.replace` cannot replace non-empty dirs).
"""
from __future__ import annotations

import errno
import json
import os
import secrets
import shutil
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Type

from .anatomy import SpecError, is_symlink_or_junction

# Proportionate local input bounds (generous for large scenes, fail-closed on corrupt headers)
MAX_ASEPRITE_BYTES = 128 * 1024 * 1024  # 128 MiB
MAX_CANVAS_DIM = 4096
MAX_CANVAS_PIXELS = 4096 * 4096
MAX_FRAMES = 4096
MAX_ZLIB_OUTPUT_BYTES = 64 * 1024 * 1024  # 64 MiB

STAGE_PREFIX = ".ps_stage_"
BACKUP_PREFIX = ".ps_backup_"

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def validate_file_size(
    size_bytes: int,
    *,
    max_bytes: int = MAX_ASEPRITE_BYTES,
    label: str = "file",
    err_cls: Type[SpecError] = SpecError,
    code: str = "input-too-large",
) -> None:
    if size_bytes < 0 or size_bytes > max_bytes:
        raise err_cls(
            f"{code}: {label} size {size_bytes} bytes exceeds local safety bound ({max_bytes} bytes)",
            code=code,
        )


def validate_canvas_bounds(
    width: int,
    height: int,
    *,
    frames: int = 1,
    max_dim: int = MAX_CANVAS_DIM,
    max_pixels: int = MAX_CANVAS_PIXELS,
    max_frames: int = MAX_FRAMES,
    label: str = "canvas",
    err_cls: Type[SpecError] = SpecError,
    code: str = "invalid-dimensions",
) -> None:
    if width <= 0 or height <= 0 or frames <= 0:
        raise err_cls(
            f"{code}: {label} dimensions {width}x{height} frames={frames} must be positive",
            code=code,
        )
    if width > max_dim or height > max_dim or (width * height) > max_pixels:
        raise err_cls(
            f"{code}: {label} {width}x{height} exceeds local safety bound ({max_dim}x{max_dim}, {max_pixels} px)",
            code=code,
        )
    if frames > max_frames:
        raise err_cls(
            f"{code}: {label} frame count {frames} exceeds local safety bound ({max_frames})",
            code=code,
        )


def decompress_zlib_bounded(
    payload: bytes,
    *,
    max_output_bytes: int = MAX_ZLIB_OUTPUT_BYTES,
    err_cls: Type[SpecError] = SpecError,
    code: str = "corrupt-aseprite-chunk",
    context: str = "zlib stream",
) -> bytes:
    """Streaming bounded zlib decompression that fails closed before allocating excess RAM."""
    if max_output_bytes <= 0:
        raise err_cls(f"{code}: invalid decompression cap {max_output_bytes} for {context}", code=code)
    dobj = zlib.decompressobj()
    try:
        out = dobj.decompress(payload, max_output_bytes + 1)
    except zlib.error as exc:
        raise err_cls(f"{code}: zlib decompression failed for {context}: {exc}", code=code) from exc
    if len(out) > max_output_bytes or dobj.unconsumed_tail:
        raise err_cls(
            f"{code}: {context} decompressed size exceeds cap ({max_output_bytes} bytes)",
            code=code,
        )
    try:
        tail = dobj.flush(max_output_bytes + 1 - len(out))
    except zlib.error as exc:
        raise err_cls(f"{code}: zlib flush failed for {context}: {exc}", code=code) from exc
    total = out + tail
    if len(total) > max_output_bytes:
        raise err_cls(
            f"{code}: {context} decompressed size exceeds cap ({max_output_bytes} bytes)",
            code=code,
        )
    return total


def sanitize_layer_filename(
    name: str,
    *,
    used: Optional[Set[str]] = None,
    fallback: str = "layer",
) -> str:
    """Convert an arbitrary layer name into a cross-platform safe, collision-free directory/file stem."""
    cleaned = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(name)).strip("._ ")
    if not cleaned:
        cleaned = fallback
    stem_upper = cleaned.split(".", 1)[0].upper()
    if stem_upper in _WINDOWS_RESERVED_NAMES:
        cleaned = f"{fallback}_{cleaned}"
    if used is None:
        return cleaned
    cand = cleaned
    n = 2
    while cand.lower() in used:
        cand = f"{cleaned}_{n}"
        n += 1
    used.add(cand.lower())
    return cand


def assert_tree_no_symlinks_or_junctions(root_dir: Path) -> None:
    """Recursively verify that an existing directory tree contains zero symlinks or junctions."""
    if is_symlink_or_junction(root_dir):
        raise SpecError(
            f"path-escapes-trusted-root: symlink/junction target {root_dir}",
            code="path-escapes-trusted-root",
        )
    if not root_dir.exists():
        return
    if not root_dir.is_dir():
        raise SpecError(
            f"path-escapes-trusted-root: {root_dir} is not a directory",
            code="path-escapes-trusted-root",
        )
    stack = [root_dir]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    ep = Path(entry.path)
                    if is_symlink_or_junction(ep):
                        raise SpecError(
                            f"path-escapes-trusted-root: symlink/junction inside export root {ep}",
                            code="path-escapes-trusted-root",
                        )
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(ep)
        except OSError as exc:
            raise SpecError(
                f"path-escapes-trusted-root: cannot scan {cur}: {exc}",
                code="path-escapes-trusted-root",
            ) from exc


def _ancestor_chain(path: Path) -> List[Path]:
    parts = path.parts
    if not parts:
        return []
    cur = Path(parts[0])
    chain = [cur]
    for seg in parts[1:]:
        cur = cur / seg
        chain.append(cur)
    return chain


class StagedPackagePublisher:
    """Same-volume whole-package staging with honest Windows rollback-swap semantics (ED-02).

    Guarantees:
      - Staging dir is ALWAYS created under `out_dir.parent` (same volume, never `%TEMP%`).
      - Mid-staging failures leave any existing `out_dir` byte-identical and remove `.ps_stage_*`.
      - First-time publish (`out_dir` absent): `SINGLE_RENAME_FIRST_PUBLISH`.
      - Replacing existing non-empty `out_dir`: `BEST_EFFORT_ROLLBACK_SWAP` with `.ps_backup_*`
        protection and automatic rollback on Step-2 failure. On Windows there is a brief
        millisecond directory-absent gap between Step 1 and Step 2; zero mixed old/new files
        are ever exposed.
    """

    def __init__(
        self,
        out_dir: Path | str,
        *,
        rename_fn: Callable[[str, str], None] = os.rename,
    ) -> None:
        raw_out = Path(out_dir)
        out_abs = Path(os.path.abspath(str(raw_out)))
        if out_abs == out_abs.parent:
            raise SpecError(
                "untrusted-workspace-root: export root cannot be filesystem/drive root",
                code="untrusted-workspace-root",
            )

        # Validate ancestor chain up to out_abs without creating out_abs itself
        parent_chain = _ancestor_chain(out_abs.parent)
        for prefix in parent_chain:
            if prefix.exists():
                if is_symlink_or_junction(prefix):
                    raise SpecError(
                        f"path-escapes-trusted-root: symlink/junction ancestor {prefix}",
                        code="path-escapes-trusted-root",
                    )
                if not prefix.is_dir():
                    raise SpecError(
                        f"path-escapes-trusted-root: {prefix} is not a directory",
                        code="path-escapes-trusted-root",
                    )
            else:
                try:
                    os.mkdir(prefix)
                except FileExistsError:
                    pass
                except OSError as exc:
                    raise SpecError(
                        f"cross-volume-staging-unsupported: cannot create parent directory {prefix}: {exc}",
                        code="cross-volume-staging-unsupported",
                    ) from exc
                if is_symlink_or_junction(prefix) or not prefix.is_dir():
                    raise SpecError(
                        f"path-escapes-trusted-root: created ancestor {prefix} failed validation",
                        code="path-escapes-trusted-root",
                    )

        # Validate existing destination (leaf & subtree) before creating staging
        if is_symlink_or_junction(out_abs):
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction destination {out_abs}",
                code="path-escapes-trusted-root",
            )
        if out_abs.exists():
            assert_tree_no_symlinks_or_junctions(out_abs)

        token = f"{os.getpid()}_{secrets.token_hex(6)}"
        safe_name = sanitize_layer_filename(out_abs.name, fallback="pkg")
        self._out_abs = out_abs
        self._parent_abs = out_abs.parent
        self._stage_dir = self._parent_abs / f"{STAGE_PREFIX}{safe_name}_{token}"
        self._backup_dir = self._parent_abs / f"{BACKUP_PREFIX}{safe_name}_{token}"
        self._rename_fn = rename_fn
        self._committed = False
        self._aborted = False
        self.publication_mode: Optional[str] = None

        try:
            os.mkdir(self._stage_dir)
        except OSError as exc:
            raise SpecError(
                f"cross-volume-staging-unsupported: cannot create same-volume staging dir under {self._parent_abs}: {exc}",
                code="cross-volume-staging-unsupported",
            ) from exc

    @property
    def stage_dir(self) -> Path:
        return self._stage_dir

    @property
    def target_dir(self) -> Path:
        return self._out_abs

    def write_bytes(self, rel_dir_parts: Sequence[str], filename: str, payload: bytes) -> Path:
        if not filename or filename in (".", "..") or "/" in filename or "\\" in filename or "\x00" in filename:
            raise SpecError(f"invalid-relative-path: invalid file name {filename!r}", code="invalid-relative-path")
        cur = self._stage_dir
        for seg in rel_dir_parts:
            if not seg or seg in (".", "..") or "/" in seg or "\\" in seg or "\x00" in seg:
                raise SpecError(f"invalid-relative-path: bad subdir component {seg!r}", code="invalid-relative-path")
            cur = cur / seg
            cur.mkdir(exist_ok=True)
        dst = cur / filename
        with open(dst, "wb") as fh:
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        return dst

    def abort(self) -> None:
        if self._aborted or self._committed:
            return
        self._aborted = True
        if self._stage_dir.exists():
            shutil.rmtree(self._stage_dir, ignore_errors=True)

    def commit(self, *, require_manifest_json: bool = False) -> str:
        if self._committed:
            return self.publication_mode or "SINGLE_RENAME_FIRST_PUBLISH"
        if self._aborted:
            raise SpecError("staged export already aborted", code="export-swap-failed")

        # Re-verify parent & target have not been swapped to a symlink/junction during build
        for prefix in _ancestor_chain(self._parent_abs):
            if is_symlink_or_junction(prefix):
                self.abort()
                raise SpecError(
                    f"path-escapes-trusted-root: ancestor symlink/junction {prefix}",
                    code="path-escapes-trusted-root",
                )
        if is_symlink_or_junction(self._out_abs):
            self.abort()
            raise SpecError(
                f"path-escapes-trusted-root: symlink/junction destination {self._out_abs}",
                code="path-escapes-trusted-root",
            )
        if self._out_abs.exists():
            try:
                assert_tree_no_symlinks_or_junctions(self._out_abs)
            except SpecError:
                self.abort()
                raise

        has_manifest = (self._stage_dir / "manifest.json").is_file()
        if require_manifest_json and not has_manifest:
            self.abort()
            raise SpecError("missing-referenced-file: staged package missing manifest.json", code="missing-referenced-file")

        # Case 1: First-time publication (destination absent) -> single same-volume rename
        if not self._out_abs.exists():
            try:
                self._rename_fn(str(self._stage_dir), str(self._out_abs))
            except OSError as exc:
                self.abort()
                if exc.errno == errno.EXDEV:
                    raise SpecError(
                        f"cross-volume-staging-unsupported: rename across volumes failed ({exc})",
                        code="cross-volume-staging-unsupported",
                    ) from exc
                raise SpecError(f"export-publish-failed: {exc}", code="export-publish-failed") from exc
            self._committed = True
            self.publication_mode = "SINGLE_RENAME_FIRST_PUBLISH"
            return self.publication_mode

        # Case 2: Existing destination -> BEST_EFFORT_ROLLBACK_SWAP
        try:
            self._rename_fn(str(self._out_abs), str(self._backup_dir))
        except PermissionError as exc:
            self.abort()
            raise SpecError(
                f"export-destination-locked: cannot move existing {self._out_abs} (close open handles such as Aseprite/Explorer): {exc}",
                code="export-destination-locked",
            ) from exc
        except OSError as exc:
            self.abort()
            if exc.errno == errno.EXDEV:
                raise SpecError(
                    f"cross-volume-staging-unsupported: backup rename failed across volumes ({exc})",
                    code="cross-volume-staging-unsupported",
                ) from exc
            raise SpecError(
                f"export-destination-locked: cannot move existing {self._out_abs}: {exc}",
                code="export-destination-locked",
            ) from exc

        # Step 2: Move complete staged dir into place; roll back immediately on failure
        try:
            self._rename_fn(str(self._stage_dir), str(self._out_abs))
        except OSError as exc:
            # Attempt automatic rollback of backup -> out_abs
            try:
                self._rename_fn(str(self._backup_dir), str(self._out_abs))
            except OSError as rb_exc:
                # Preserve BOTH backup and stage dirs so user loses zero data!
                self._aborted = True
                raise SpecError(
                    f"export-swap-rollback-failed: publish failed ({exc}) AND rollback failed ({rb_exc}); "
                    f"previous package preserved at {self._backup_dir}, staged package at {self._stage_dir}",
                    code="export-swap-rollback-failed",
                ) from rb_exc
            self.abort()
            if exc.errno == errno.EXDEV:
                raise SpecError(
                    f"cross-volume-staging-unsupported: publish rename across volumes failed and original destination restored ({exc})",
                    code="cross-volume-staging-unsupported",
                ) from exc
            raise SpecError(
                f"export-swap-failed-rolled-back: publish rename failed ({exc}); previous destination restored intact",
                code="export-swap-failed-rolled-back",
            ) from exc

        # Step 3: Confirm destination readable (and manifest JSON valid if present) BEFORE deleting backup
        if has_manifest:
            try:
                json.loads((self._out_abs / "manifest.json").read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise SpecError(
                    f"export-verify-failed: published manifest unreadable ({exc}); backup preserved at {self._backup_dir}",
                    code="export-verify-failed",
                ) from exc

        shutil.rmtree(self._backup_dir, ignore_errors=True)
        self._committed = True
        self.publication_mode = "BEST_EFFORT_ROLLBACK_SWAP"
        return self.publication_mode

    def __enter__(self) -> "StagedPackagePublisher":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.abort()
        elif not self._committed:
            self.commit()


def cleanup_orphaned_staging_dirs(
    parent_dir: Path | str,
    target_name: str,
    *,
    require_valid_manifest: bool = True,
) -> Dict[str, List[str]]:
    """Remove abandoned `.ps_stage_*` directories safely; preserve `.ps_backup_*` unless target is verified valid."""
    parent = Path(parent_dir)
    if not parent.is_dir():
        return {"removed_stages": [], "removed_backups": [], "preserved_backups": []}

    safe_name = sanitize_layer_filename(target_name, fallback="pkg")
    stage_prefix = f"{STAGE_PREFIX}{safe_name}_"
    backup_prefix = f"{BACKUP_PREFIX}{safe_name}_"

    target = parent / target_name
    target_valid = target.is_dir() and not is_symlink_or_junction(target)
    if target_valid and require_valid_manifest:
        mpath = target / "manifest.json"
        if not mpath.is_file():
            target_valid = False
        else:
            try:
                json.loads(mpath.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                target_valid = False

    removed_stages: List[str] = []
    removed_backups: List[str] = []
    preserved_backups: List[str] = []

    for entry in sorted(parent.iterdir(), key=lambda p: p.name):
        if is_symlink_or_junction(entry) or not entry.is_dir():
            continue
        if entry.name.startswith(stage_prefix):
            shutil.rmtree(entry, ignore_errors=True)
            removed_stages.append(entry.name)
        elif entry.name.startswith(backup_prefix):
            if target_valid:
                shutil.rmtree(entry, ignore_errors=True)
                removed_backups.append(entry.name)
            else:
                preserved_backups.append(entry.name)

    return {
        "removed_stages": removed_stages,
        "removed_backups": removed_backups,
        "preserved_backups": preserved_backups,
    }
