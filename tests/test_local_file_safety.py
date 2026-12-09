"""R0.3 tests — Local File Safety, Input Bounds, Path Containment & Windows Same-Volume Staging (ED-02)."""
from __future__ import annotations

import errno
import json
import os
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest

from pixelsmith.anatomy import SpecError
from pixelsmith.anim import load_spec
from pixelsmith.aseprite_io import (
    ASE_FRAME_MAGIC,
    ASE_HEADER_MAGIC,
    CEL_TYPE_COMPRESSED,
    CHUNK_CEL,
    CHUNK_LAYER,
    CHUNK_PALETTE,
    LAYER_TYPE_IMAGE,
    AsepriteFormatError,
    _pack_chunk,
    _pack_string,
    import_aseprite_to_dir,
    read_aseprite,
)
from pixelsmith.grid import Grid
from pixelsmith.palette import load_palette
from pixelsmith.ref_intel import RefIntelError, convert_ref_analysis
from pixelsmith.repair import RepairScopeError, validate_repair_scope
from pixelsmith.safety import (
    BACKUP_PREFIX,
    STAGE_PREFIX,
    StagedPackagePublisher,
    cleanup_orphaned_staging_dirs,
    decompress_zlib_bounded,
    sanitize_layer_filename,
)


def _build_raw_ase(
    *,
    width: int = 4,
    height: int = 4,
    color_depth: int = 8,
    n_frames: int = 1,
    frame_chunks: list[list[bytes]],
) -> bytes:
    frames_out = []
    for chunks in frame_chunks:
        payload = b"".join(chunks)
        n_c = len(chunks)
        fhdr = struct.pack("<IHHH2sI", 16 + len(payload), ASE_FRAME_MAGIC, n_c, 100, b"\x00\x00", n_c)
        frames_out.append(fhdr + payload)
    body = b"".join(frames_out)
    hdr = struct.pack(
        "<IHHHHHIHIIB3sHBBhhHH84s",
        128 + len(body),
        ASE_HEADER_MAGIC,
        n_frames,
        width,
        height,
        color_depth,
        1,
        100,
        0,
        0,
        0,
        b"\x00\x00\x00",
        256,
        1,
        1,
        0,
        0,
        16,
        16,
        b"\x00" * 84,
    )
    return hdr + body


# ---------------------------------------------------------------------------
# 1. All 7 Planned Windows Same-Volume Staging & Rollback-Swap Tests (ED-02)
# ---------------------------------------------------------------------------


def test_same_volume_first_time_publish(tmp_path: Path):
    """First-time publish creates staging strictly under out_dir.parent and publishes via single rename."""
    dest = tmp_path / "pkg_out"
    assert not dest.exists()
    with StagedPackagePublisher(dest) as pub:
        # Staging dir MUST be a sibling on the same volume (out_dir.parent), never %TEMP%
        assert pub.stage_dir.parent == dest.parent
        assert pub.stage_dir.name.startswith(STAGE_PREFIX)
        assert not dest.exists()  # Zero partial exposure during staging
        pub.write_bytes(("layers", "bg"), "image.png", b"PNGDATA")
        pub.write_bytes((), "manifest.json", json.dumps({"schema": "test", "ok": True}).encode("utf-8"))
        assert not dest.exists()
    assert pub.publication_mode == "SINGLE_RENAME_FIRST_PUBLISH"
    assert (dest / "layers" / "bg" / "image.png").read_bytes() == b"PNGDATA"
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["ok"] is True
    assert not any(p.name.startswith(STAGE_PREFIX) for p in tmp_path.iterdir())


def test_cross_volume_staging_rejected(tmp_path: Path):
    """EXDEV cross-volume rename fails closed with typed SpecError and leaves destination untouched."""
    dest = tmp_path / "cross_vol_out"

    def _exdev_rename(src: str, dst: str) -> None:
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    with pytest.raises(SpecError) as exc:
        with StagedPackagePublisher(dest, rename_fn=_exdev_rename) as pub:
            pub.write_bytes((), "manifest.json", b"{}")
    assert exc.value.code == "cross-volume-staging-unsupported"
    assert not dest.exists()
    assert not any(p.name.startswith(STAGE_PREFIX) for p in tmp_path.iterdir())


def test_existing_nonempty_destination_swap(tmp_path: Path):
    """Replacing an existing populated destination swaps cleanly via BEST_EFFORT_ROLLBACK_SWAP and removes backup."""
    dest = tmp_path / "existing_pkg"
    (dest / "layers").mkdir(parents=True)
    (dest / "layers" / "old.png").write_bytes(b"OLD_BYTES")
    (dest / "manifest.json").write_text('{"version": 1}\n', encoding="utf-8")

    with StagedPackagePublisher(dest) as pub:
        pub.write_bytes(("layers",), "new.png", b"NEW_BYTES")
        pub.write_bytes((), "manifest.json", b'{"version": 2}\n')
        # Existing destination remains untouched during staging
        assert (dest / "layers" / "old.png").read_bytes() == b"OLD_BYTES"

    assert pub.publication_mode == "BEST_EFFORT_ROLLBACK_SWAP"
    assert not (dest / "layers" / "old.png").exists()
    assert (dest / "layers" / "new.png").read_bytes() == b"NEW_BYTES"
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["version"] == 2
    assert not any(p.name.startswith((STAGE_PREFIX, BACKUP_PREFIX)) for p in tmp_path.iterdir())


def test_mid_staging_failure_preserves_existing_package(tmp_path: Path):
    """An exception raised mid-staging cleans up .ps_stage_* and leaves existing out_dir byte-identical."""
    dest = tmp_path / "stable_pkg"
    dest.mkdir()
    (dest / "manifest.json").write_text('{"keep": true}\n', encoding="utf-8")
    (dest / "frame.png").write_bytes(b"ORIGINAL_PNG")

    with pytest.raises(RuntimeError, match="boom"):
        with StagedPackagePublisher(dest) as pub:
            pub.write_bytes((), "frame.png", b"PARTIAL_NEW")
            raise RuntimeError("boom")

    assert (dest / "frame.png").read_bytes() == b"ORIGINAL_PNG"
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["keep"] is True
    assert not any(p.name.startswith((STAGE_PREFIX, BACKUP_PREFIX)) for p in tmp_path.iterdir())


def test_mid_swap_failure_rolls_back_backup(tmp_path: Path):
    """Failure on Step 2 (moving stage -> dest) triggers automatic rollback restoring backup -> dest."""
    dest = tmp_path / "rollback_pkg"
    dest.mkdir()
    (dest / "manifest.json").write_text('{"gen": "original"}\n', encoding="utf-8")

    calls = {"n": 0}

    def _fail_second_rename(src: str, dst: str) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError(errno.EACCES, "simulated Step-2 swap error")
        os.rename(src, dst)

    with pytest.raises(SpecError) as exc:
        with StagedPackagePublisher(dest, rename_fn=_fail_second_rename) as pub:
            pub.write_bytes((), "manifest.json", b'{"gen": "new"}\n')

    assert exc.value.code == "export-swap-failed-rolled-back"
    assert calls["n"] == 3  # 1: dest->backup, 2: stage->dest (fail), 3: backup->dest (rollback)
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["gen"] == "original"
    assert not any(p.name.startswith((STAGE_PREFIX, BACKUP_PREFIX)) for p in tmp_path.iterdir())


def test_locked_file_permission_error_windows(tmp_path: Path):
    """Simulated Windows open-handle PermissionError on Step 1 fails closed, cleans stage, leaves dest untouched."""
    dest = tmp_path / "locked_pkg"
    dest.mkdir()
    (dest / "manifest.json").write_text('{"locked": true}\n', encoding="utf-8")

    def _locked_rename(src: str, dst: str) -> None:
        raise PermissionError(errno.EACCES, "WinError 32: file in use by another process")

    with pytest.raises(SpecError) as exc:
        with StagedPackagePublisher(dest, rename_fn=_locked_rename) as pub:
            pub.write_bytes((), "manifest.json", b'{"locked": false}\n')

    assert exc.value.code == "export-destination-locked"
    assert json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["locked"] is True
    assert not any(p.name.startswith((STAGE_PREFIX, BACKUP_PREFIX)) for p in tmp_path.iterdir())


def test_orphan_cleanup_preserves_backup_without_valid_dest(tmp_path: Path):
    """Orphan cleanup removes abandoned .ps_stage_* but NEVER deletes .ps_backup_* unless dest has valid manifest."""
    stale_stage = tmp_path / f"{STAGE_PREFIX}my_pkg_999_abcdef"
    stale_backup = tmp_path / f"{BACKUP_PREFIX}my_pkg_999_abcdef"
    stale_stage.mkdir()
    (stale_stage / "partial.png").write_bytes(b"x")
    stale_backup.mkdir()
    (stale_backup / "manifest.json").write_text('{"good": 1}\n', encoding="utf-8")

    # Case A: dest does not exist -> remove stage, PRESERVE backup!
    res1 = cleanup_orphaned_staging_dirs(tmp_path, "my_pkg", require_valid_manifest=True)
    assert stale_stage.name in res1["removed_stages"]
    assert not stale_stage.exists()
    assert stale_backup.name in res1["preserved_backups"]
    assert stale_backup.exists()

    # Case B: dest exists with corrupt manifest -> STILL preserve backup!
    dest = tmp_path / "my_pkg"
    dest.mkdir()
    (dest / "manifest.json").write_text("{not-json", encoding="utf-8")
    res2 = cleanup_orphaned_staging_dirs(tmp_path, "my_pkg", require_valid_manifest=True)
    assert stale_backup.name in res2["preserved_backups"]
    assert stale_backup.exists()

    # Case C: dest exists with valid manifest -> safe to clean backup!
    (dest / "manifest.json").write_text('{"good": 2}\n', encoding="utf-8")
    res3 = cleanup_orphaned_staging_dirs(tmp_path, "my_pkg", require_valid_manifest=True)
    assert stale_backup.name in res3["removed_backups"]
    assert not stale_backup.exists()


# ---------------------------------------------------------------------------
# 2. Input Bounds, Streaming Zlib Bomb, Sparse Palette & Reserved Names
# ---------------------------------------------------------------------------


def test_zlib_bomb_and_oversized_aseprite_header_fail_closed(tmp_path: Path):
    """Zip-bomb cel and 65535x65535 Aseprite header fail closed quickly without huge allocations."""
    # Direct bounded zlib helper rejects bomb > cap
    bomb = zlib.compress(b"\x00" * (2 * 1024 * 1024))
    with pytest.raises(SpecError) as exc_z:
        decompress_zlib_bounded(bomb, max_output_bytes=4096)
    assert exc_z.value.code == "corrupt-aseprite-chunk"

    # Aseprite cel claiming 2x2 (4 bytes) but containing 2MB zlib bomb
    layer_c = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("s"),
    )
    cel_bomb = _pack_chunk(
        CHUNK_CEL,
        struct.pack("<HhhBHh5sHH", 0, 0, 0, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + bomb,
    )
    p_bomb = tmp_path / "bomb.aseprite"
    p_bomb.write_bytes(_build_raw_ase(width=4, height=4, frame_chunks=[[layer_c, cel_bomb]]))
    with pytest.raises(AsepriteFormatError) as exc_ab:
        read_aseprite(p_bomb)
    assert exc_ab.value.code == "corrupt-aseprite-chunk"

    # Oversized 65535x65535 canvas header fails closed before allocating arrays
    p_huge = tmp_path / "huge.aseprite"
    p_huge.write_bytes(_build_raw_ase(width=65535, height=65535, frame_chunks=[[]]))
    with pytest.raises(AsepriteFormatError) as exc_h:
        read_aseprite(p_huge)
    assert exc_h.value.code == "corrupt-aseprite-chunk"


def test_aseprite_sparse_palette_and_256_slot_palette_with_few_used_colors(tmp_path: Path):
    """256-slot palette using only 2 colors (including high index 200) imports without false palette-exceeds-62."""
    # Build 256-entry palette chunk (indices 0..255)
    pal_body = bytearray(struct.pack("<III8s", 256, 0, 255, b"\x00" * 8))
    for i in range(256):
        pal_body += struct.pack("<HBBBB", 0, i, (i * 3) % 256, (i * 7) % 256, 255)
    pal_chunk = _pack_chunk(CHUNK_PALETTE, bytes(pal_body))
    layer_c = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("CON"),
    )
    layer_c2 = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("arm/l"),
    )
    layer_c3 = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("arm_l"),
    )
    # Pixels use transparent=0 and high palette indices 100 and 200 (only 2 opaque colors!)
    pix = bytes([0, 100, 200, 0])
    cel0 = _pack_chunk(
        CHUNK_CEL,
        struct.pack("<HhhBHh5sHH", 0, 0, 0, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + zlib.compress(pix),
    )
    ase_p = tmp_path / "pal256_2used.aseprite"
    ase_p.write_bytes(_build_raw_ase(width=2, height=2, frame_chunks=[[pal_chunk, layer_c, layer_c2, layer_c3, cel0]]))

    doc = read_aseprite(ase_p)
    assert len(doc.palette) == 2
    assert (100, (100 * 3) % 256, (100 * 7) % 256) in doc.palette
    assert (200, (200 * 3) % 256, (200 * 7) % 256) in doc.palette

    # Import into directory: reserved Windows name "CON" and colliding "arm/l" vs "arm_l" stay distinct and valid!
    imp = import_aseprite_to_dir(ase_p, tmp_path / "imp_safe")
    out_dirs = [Path(paths[0]).parent.name for paths in imp["layer_pgrids"].values()]
    assert len(set(d.lower() for d in out_dirs)) == 3
    assert all(d.upper() != "CON" for d in out_dirs)


def test_layer_filename_sanitization_reserved_names_and_collisions():
    used: set[str] = set()
    a = sanitize_layer_filename("CON", used=used)
    b = sanitize_layer_filename("con.txt", used=used)
    c = sanitize_layer_filename("arm/l", used=used)
    d = sanitize_layer_filename("arm_l", used=used)
    assert a.upper() != "CON"
    assert len({a.lower(), b.lower(), c.lower(), d.lower()}) == 4


def test_path_containment_blocks_escape_in_override_patch_ref_intel_and_repair(tmp_path: Path):
    """Path traversal `../` fails closed in flat override_patch, ref_intel artifacts, and repair_scope mask."""
    ws = tmp_path / "proj"
    ws.mkdir()
    outside_file = tmp_path / "outside.patch"
    outside_file.write_text("set 0,0 0\n", encoding="utf-8")

    # 1. Flat anim spec with escaping override_patch
    pal = load_palette("sweetie16")
    Grid.blank(8, 8, pal).save(str(ws / "master.pgrid"))
    (ws / "spec.json").write_text(
        json.dumps(
            {
                "name": "escape_flat",
                "master": "master.pgrid",
                "frames": [
                    {"id": "f0", "kind": "key", "duration_ms": 100, "grid": "master.pgrid"},
                    {"id": "f1", "kind": "key", "duration_ms": 100, "base": "f0", "override_patch": "../outside.patch"},
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SpecError) as exc_ov:
        load_spec(str(ws / "spec.json"), workspace_root=str(ws))
    assert exc_ov.value.code in ("path-escapes-trusted-root", "invalid-relative-path")

    # 2. ref_analysis.json escaping src_dir
    ref_dir = ws / "ref"
    ref_dir.mkdir()
    (tmp_path / "outside.pgrid").write_text((ws / "master.pgrid").read_text(encoding="utf-8"), encoding="utf-8")
    (ref_dir / "ref_analysis.json").write_text(
        json.dumps(
            {
                "schema": "pixelsmith-ref-analysis/1",
                "source_image": "x.png",
                "output_size": [8, 8],
                "artifacts": {"snapped_pgrid": "../../outside.pgrid", "draft_parts": "draft.parts"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(RefIntelError) as exc_ref:
        convert_ref_analysis(ref_dir / "ref_analysis.json", ws / "converted")
    assert exc_ref.value.code in ("path-escapes-trusted-root", "invalid-relative-path")

    # 3. repair_scope permitted_coupled_mask escaping scope_dir
    (tmp_path / "outside.mask").write_text("pixelsmith-mask v1\nsize 8x8\n---\n" + ("........\n" * 8), encoding="utf-8")
    with pytest.raises(RepairScopeError) as exc_rep:
        validate_repair_scope(
            {
                "schema": "pixelsmith-repair-scope/1",
                "reason": "test containment",
                "target_frames": ["f1"],
                "permitted_coupled_mask": "../outside.mask",
            },
            scope_dir=ws,
        )
    assert exc_rep.value.code in ("path-escapes-trusted-root", "invalid-relative-path")
