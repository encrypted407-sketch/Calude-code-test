# BUS vs STICKMAN — Blender action short

A 19-second (456 frames, 24 fps, 1280×720) fully rendered Blender/Cycles animation.
A city bus "clones" a minibus out of flying voxels. Then a stickman fights both of them on a
computer desk, with the Windows-style desktop wallpaper glowing on the monitor behind them.

**Final video:** `bus_vs_stickman.mp4`

## Shots (all orthographic; isometric = 54.74° tilt, 45° yaw)
| Frames | Camera | Action |
|---|---|---|
| 1–72 | Isometric | Bus drives across the desk past the keyboard |
| 73–168 | Front orthographic | Bus shudders and shoots 270 voxel clones out of its roof hatch; they build a minibus bottom-up (MoGraph-style cloner + step effector), white flash, real minibus pops in |
| 169–216 | Reverse isometric | Stickman drops from the sky, superhero landing (impact frame) |
| 217–300 | Front orthographic | Minibus charges; stickman backflips over it, side-kicks it (impact frames), minibus tumbles away |
| 301–380 | Iso → ortho close-up → iso | Bus charges, stickman punches it (4 impact frames), bus flies into the monitor and cracks the screen (impact frames, glitch, "BUS.exe has stopped working") |
| 381–456 | Isometric pull-back | Victory pose, K.O., fade out |

## Pipeline (`scripts/`)
1. `make_textures.py`: draws the desktop wallpaper and the cracked/glitched version (PIL).
2. `build_scene.py`: builds every model (bus, minibus, rigged stickman, monitor, desk, keyboard, mouse, mug), the materials, lights and 8 ortho/iso cameras with marker-based cuts. It bakes all the animation and saves `bus_fight.blend`.
3. `render.py`: renders with Cycles (20 samples, OpenImageDenoise, motion blur, AgX Punchy).
4. `post.py`: anime-style impact frames (inverted B/W, radial speed lines, red duotone, white-out), camera shake, comic SFX text, title and K.O. cards, vignette and grain.
5. `make_audio.py`: synthesised sound effects (engine, voxel blips, whooshes, booms, glass crack, victory jingle).

Rebuild from scratch (needs `pip install bpy numpy pillow` and ffmpeg):
```sh
python scripts/make_textures.py textures
python scripts/build_scene.py .
python scripts/render.py .
python scripts/post.py .
python scripts/make_audio.py render/sfx.wav
ffmpeg -framerate 24 -i render/post/p_%04d.png -i render/sfx.wav -c:v libx264 -pix_fmt yuv420p -crf 18 -c:a aac -shortest bus_vs_stickman.mp4
```
`bus_fight.blend` opens directly in Blender 5.x if you want to tweak the scene by hand.
