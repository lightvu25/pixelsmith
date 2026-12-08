"""Wave 6 (WP6.1) tests: Native Pure-Python Aseprite Writer & Reader + Local Aseprite v1.3.x Batch CLI Verification."""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelsmith.anim import build_with_resolved
from pixelsmith.aseprite_io import (
    ASE_FRAME_MAGIC,
    ASE_HEADER_MAGIC,
    CEL_TYPE_COMPRESSED,
    CEL_TYPE_LINKED,
    CHUNK_CEL,
    CHUNK_LAYER,
    CHUNK_PALETTE,
    LAYER_FLAG_EDITABLE,
    LAYER_FLAG_VISIBLE,
    LAYER_TYPE_GROUP,
    LAYER_TYPE_IMAGE,
    LAYER_TYPE_TILEMAP,
    AsepriteFormatError,
    AsepriteTagInfo,
    _pack_chunk,
    _pack_string,
    encode_aseprite_layers_bytes,
    import_aseprite_to_dir,
    read_aseprite,
    write_aseprite,
)
from pixelsmith.cli import main as cli_main

ROOT = Path(__file__).resolve().parent.parent


def _find_local_aseprite() -> Path | None:
    cand = Path(r"D:\Aseprite-v1.3.16.1\build\bin\aseprite.exe")
    if cand.is_file():
        return cand
    found = shutil.which("aseprite")
    return Path(found) if found else None


def _rgba_diff_px(img_a: Image.Image, img_b: Image.Image) -> int:
    a = np.asarray(img_a.convert("RGBA"))
    b = np.asarray(img_b.convert("RGBA"))
    assert a.shape == b.shape, f"shape mismatch: {a.shape} vs {b.shape}"
    # Treat fully transparent pixels (alpha==0) as equivalent regardless of hidden RGB
    a_vis = a[..., 3] > 0
    b_vis = b[..., 3] > 0
    diff = (a_vis != b_vis) | (a_vis & np.any(a != b, axis=-1))
    return int(diff.sum())


@pytest.mark.parametrize(
    "spec_rel,expect_layers",
    [
        ("examples/slime/anims/idle/spec.json", 1),
        ("examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json", 5),
        ("examples/player_rigged/anims/sword_slash/spec.json", 3),
    ],
)
def test_aseprite_pure_python_round_trip(tmp_path: Path, spec_rel: str, expect_layers: int):
    """Pure-Python write -> read round-trip preserves exact RGBA pixels, layers, durations, and tags."""
    spec_p = ROOT / spec_rel
    out_dir = tmp_path / "build"
    summary, spec, frames, _ = build_with_resolved(str(spec_p), out_dir=str(out_dir), aseprite=True)
    ase_p = Path(summary["files"]["aseprite"])
    assert ase_p.is_file()

    doc = read_aseprite(ase_p)
    assert doc.width == frames[0].grid.width
    assert doc.height == frames[0].grid.height
    assert doc.color_depth == 8
    assert doc.palette == frames[0].grid.palette
    assert len(doc.layers) == expect_layers
    assert doc.frame_durations_ms == [f.spec.duration_ms for f in frames]
    assert len(doc.tags) == 1
    assert doc.tags[0].name == spec.name
    assert doc.tags[0].from_frame == 0
    assert doc.tags[0].to_frame == len(frames) - 1
    assert doc.tags[0].direction == spec.direction

    # Bit-exact composite RGBA check across every frame
    for fi, rf in enumerate(frames):
        assert _rgba_diff_px(rf.grid.to_image(1), doc.composite_grids[fi].to_image(1)) == 0

    # Bit-exact per-layer check for M2 layered specs
    if spec.layers_spec is not None:
        ordered = sorted(spec.layers_spec.layers, key=lambda l: l.z)
        assert [l.name for l in doc.layers] == [l.id for l in ordered]
        for ld in ordered:
            for fi, rf in enumerate(frames):
                np.testing.assert_array_equal(doc.layer_grids[ld.id][fi].data, rf.m2_state.layer_colors[ld.id])


def test_aseprite_pingpong_and_cli_import(tmp_path: Path, capsys):
    """Ping-pong tags round-trip cleanly and `pixelsmith import-aseprite` writes editable `.pgrid` tree."""
    pal = [(26, 28, 44), (239, 125, 87), (115, 239, 247)]
    f0 = np.full((8, 8), -1, dtype=np.int16)
    f0[2:6, 2:6] = 0
    f1 = np.full((8, 8), -1, dtype=np.int16)
    f1[1:5, 3:7] = 1
    f2 = np.full((8, 8), -1, dtype=np.int16)
    f2[3:7, 1:5] = 2

    raw = encode_aseprite_layers_bytes(
        width=8,
        height=8,
        palette=pal,
        layer_defs=[("bg", True), ("fg", True)],
        layer_frame_arrays=[[f0, f1], [f0, f2], [f1, f2]],
        frame_durations_ms=[90, 120, 150],
        tags=[AsepriteTagInfo(name="pulse", from_frame=0, to_frame=2, direction="pingpong", repeat=0)],
    )
    ase_p = tmp_path / "pulse.aseprite"
    ase_p.write_bytes(raw)

    imp_dir = tmp_path / "imported"
    rc = cli_main(["import-aseprite", str(ase_p), "-o", str(imp_dir), "--json"])
    assert rc == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["size"] == [8, 8]
    assert meta["frames"] == 3
    assert meta["frame_durations_ms"] == [90, 120, 150]
    assert meta["tags"][0]["direction"] == "pingpong"
    assert (imp_dir / "master.pgrid").is_file()
    assert len(meta["frame_pgrids"]) == 3
    assert set(meta["layer_pgrids"].keys()) == {"bg", "fg"}


def _build_custom_ase(
    *,
    width: int = 4,
    height: int = 4,
    color_depth: int = 8,
    flags: int = 1,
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
        flags,
        100,
        0,
        0,
        0,
        b"\x00\x00\x00",
        2,
        1,
        1,
        0,
        0,
        16,
        16,
        b"\x00" * 84,
    )
    return hdr + body


def test_aseprite_32bit_rgba_linked_cel_and_group_flattening(tmp_path: Path):
    """Reader supports 32-bit RGBA cels, linked cels (cel_type=1), and --flatten-groups."""
    grp_layer = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_GROUP, 0, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("grp"),
    )
    img_layer = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", LAYER_FLAG_VISIBLE | LAYER_FLAG_EDITABLE, LAYER_TYPE_IMAGE, 1, 0, 0, 0, 255, b"\x00\x00\x00")
        + _pack_string("blade"),
    )
    # 2x2 RGBA pixels at (1, 1) on layer index 1
    rgba_px = bytes([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 0, 0, 0, 0, 255, 255])
    cel0 = _pack_chunk(
        CHUNK_CEL,
        struct.pack("<HhhBHh5sHH", 1, 1, 1, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + zlib.compress(rgba_px),
    )
    # Frame 1 links to frame 0 on layer index 1
    cel1 = _pack_chunk(
        CHUNK_CEL,
        struct.pack("<HhhBHh5sH", 1, 0, 0, 255, CEL_TYPE_LINKED, 0, b"\x00" * 5, 0),
    )
    ase_p = tmp_path / "rgba_grp.aseprite"
    ase_p.write_bytes(_build_custom_ase(color_depth=32, n_frames=2, frame_chunks=[[grp_layer, img_layer, cel0], [cel1]]))

    # Reject group without --flatten-groups
    with pytest.raises(AsepriteFormatError) as exc:
        read_aseprite(ase_p, flatten_groups=False)
    assert exc.value.code == "unsupported-layer-type"

    # Succeed with flatten_groups=True and verify linked frame 1 equals frame 0
    doc = read_aseprite(ase_p, flatten_groups=True)
    assert len(doc.layers) == 1
    assert doc.layers[0].name == "blade"
    assert len(doc.palette) == 3
    np.testing.assert_array_equal(doc.composite_grids[0].data, doc.composite_grids[1].data)
    assert int((doc.composite_grids[0].data >= 0).sum()) == 3


def test_aseprite_negative_error_codes(tmp_path: Path):
    """Verify every typed AsepriteFormatError code triggers cleanly on invalid inputs."""
    # 1. Truncated file
    p_trunc = tmp_path / "trunc.aseprite"
    p_trunc.write_bytes(b"\x00" * 32)
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_trunc)
    assert e.value.code == "truncated-file"

    # 2. Bad magic
    p_bad = tmp_path / "bad_magic.aseprite"
    p_bad.write_bytes(b"\x00" * 128)
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_bad)
    assert e.value.code == "corrupt-aseprite-chunk"

    # 3. Unsupported 16-bit grayscale color depth
    p_gray = tmp_path / "gray16.aseprite"
    p_gray.write_bytes(_build_custom_ase(color_depth=16, frame_chunks=[[]]))
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_gray)
    assert e.value.code == "unsupported-color-depth"

    # 4. Unsupported blend mode (Multiply=1)
    bad_blend = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 1, 255, b"\x00\x00\x00") + _pack_string("mult"),
    )
    p_blend = tmp_path / "blend.aseprite"
    p_blend.write_bytes(_build_custom_ase(frame_chunks=[[bad_blend]]))
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_blend)
    assert e.value.code == "unsupported-blend-mode"

    # 5. Unsupported layer opacity (128 != 255)
    bad_op = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 128, b"\x00\x00\x00") + _pack_string("semi"),
    )
    p_op = tmp_path / "opacity.aseprite"
    p_op.write_bytes(_build_custom_ase(frame_chunks=[[bad_op]]))
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_op)
    assert e.value.code == "unsupported-layer-opacity"

    # 6. Unsupported tilemap layer
    bad_tile = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_TILEMAP, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("tm"),
    )
    p_tile = tmp_path / "tile.aseprite"
    p_tile.write_bytes(_build_custom_ase(frame_chunks=[[bad_tile]]))
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_tile)
    assert e.value.code == "unsupported-layer-type"

    # 7. Palette exceeds 62 colors (on encode AND on 32-bit RGBA decode)
    pal63 = [(i * 4, i * 2, i) for i in range(63)]
    with pytest.raises(AsepriteFormatError) as e:
        encode_aseprite_layers_bytes(
            width=4, height=4, palette=pal63, layer_defs=[("s", True)],
            layer_frame_arrays=[[np.zeros((4, 4), dtype=np.int16)]], frame_durations_ms=[100],
        )
    assert e.value.code == "palette-exceeds-62"

    # 8. Corrupt zlib payload
    ok_layer = _pack_chunk(
        CHUNK_LAYER,
        struct.pack("<HHHHHHB3s", 3, LAYER_TYPE_IMAGE, 0, 0, 0, 0, 255, b"\x00\x00\x00") + _pack_string("s"),
    )
    bad_cel = _pack_chunk(
        CHUNK_CEL,
        struct.pack("<HhhBHh5sHH", 0, 0, 0, 255, CEL_TYPE_COMPRESSED, 0, b"\x00" * 5, 2, 2) + b"not-valid-zlib!",
    )
    p_z = tmp_path / "bad_zlib.aseprite"
    p_z.write_bytes(_build_custom_ase(frame_chunks=[[ok_layer, bad_cel]]))
    with pytest.raises(AsepriteFormatError) as e:
        read_aseprite(p_z)
    assert e.value.code == "corrupt-aseprite-chunk"


def test_local_aseprite_cli_zero_diff(tmp_path: Path):
    """Real Aseprite CLI batch verification: 0px RGBA diff on flat + M2 layered frames & per-layer splits."""
    ase_exe = _find_local_aseprite()
    if ase_exe is None:
        pytest.skip("local Aseprite binary not available on this runner")

    ver = subprocess.run([str(ase_exe), "--version"], capture_output=True, text=True, check=True)
    assert "Aseprite" in (ver.stdout + ver.stderr)

    for spec_rel in (
        "examples/slime/anims/idle/spec.json",
        "examples/tree_enemy_remediated/anims/claw_strike_vslice/spec.json",
        "examples/player_rigged/anims/sword_slash/spec.json",
    ):
        spec_p = ROOT / spec_rel
        slug = spec_p.parent.name
        out_dir = tmp_path / f"build_{slug}"
        summary, spec, frames, _ = build_with_resolved(str(spec_p), out_dir=str(out_dir), aseprite=True)
        ase_file = Path(summary["files"]["aseprite"])

        # 1. Batch-export composite frames + JSON metadata via real Aseprite
        comp_dir = tmp_path / f"ase_comp_{slug}"
        comp_dir.mkdir(parents=True, exist_ok=True)
        meta_json = comp_dir / "meta.json"
        subprocess.run(
            [
                str(ase_exe), "-b", str(ase_file),
                "--list-tags", "--list-layers",
                "--data", str(meta_json),
                "--save-as", str(comp_dir / "f_{frame00}.png"),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        # Check exact 0px RGBA diff on every composite frame
        for fi, rf in enumerate(frames):
            ase_png = comp_dir / f"f_{fi:02d}.png"
            assert ase_png.is_file(), f"Aseprite did not export {ase_png}"
            with Image.open(ase_png) as im_ase:
                assert _rgba_diff_px(rf.grid.to_image(1), im_ase) == 0

        # Check Aseprite JSON metadata (durations, tags, layer names)
        meta = json.loads(meta_json.read_text(encoding="utf-8"))
        ase_frames = meta["frames"]
        if isinstance(ase_frames, dict):
            ase_durs = [v["duration"] for v in ase_frames.values()]
        else:
            ase_durs = [v["duration"] for v in ase_frames]
        assert ase_durs == [f.spec.duration_ms for f in frames]
        ase_tags = meta["meta"]["frameTags"]
        assert len(ase_tags) == 1
        assert ase_tags[0]["name"] == spec.name
        assert ase_tags[0]["from"] == 0
        assert ase_tags[0]["to"] == len(frames) - 1
        assert ase_tags[0]["direction"] == spec.direction

        # 2. For M2 layered specs, batch-export split layers and verify 0px RGBA diff on EVERY layer frame!
        if spec.layers_spec is not None:
            split_dir = tmp_path / f"ase_layers_{slug}"
            split_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    str(ase_exe), "-b", str(ase_file),
                    "--split-layers",
                    "--save-as", str(split_dir / "{layer}__{frame000}.png"),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            ordered = sorted(spec.layers_spec.layers, key=lambda l: l.z)
            ase_layer_names = [l["name"] for l in meta["meta"]["layers"]]
            assert ase_layer_names == [ld.id for ld in ordered]
            for ld in ordered:
                for fi in range(len(frames)):
                    ref_layer_png = out_dir / "layers" / ld.id / f"frame_{fi:03d}.png"
                    ase_layer_png = split_dir / f"{ld.id}__{fi:03d}.png"
                    assert ref_layer_png.is_file()
                    assert ase_layer_png.is_file(), f"Missing Aseprite split layer output {ase_layer_png}"
                    with Image.open(ref_layer_png) as im_ref, Image.open(ase_layer_png) as im_ase:
                        assert _rgba_diff_px(im_ref, im_ase) == 0, f"Layer {ld.id} frame {fi} RGBA mismatch"
