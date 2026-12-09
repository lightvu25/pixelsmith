# Greenhouse Demo (`pixelsmith-scene/1`)

Original 96x64, 8-frame seamless atmospheric pixel-art scene demonstrating Pixelsmith's shared Aseprite-parity compositor, ordered Bayer dithering with layer-anchored UVs, harmonic loop operators, and the verified three-form output contract (`OD-F`).

## Build & Verify

```bash
pixelsmith scene build examples/greenhouse_demo/scene.json -o out/greenhouse_demo --apng --sheet --qa
pixelsmith package verify out/greenhouse_demo
```

If Aseprite CLI is installed locally, pass `--aseprite-cli PATH_TO_ASEPRITE` to either command to verify live 0px round-trip parity between Pixelsmith's compositor and Aseprite.
