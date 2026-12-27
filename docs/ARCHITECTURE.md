# How it fits together

```
Electron app (app/) --JSON lines over stdin/stdout--> Python engine (engine/) --> FFmpeg
      |                                                   |
      | WebGL preview, same math as exports               | writes resolve_grade.txt, resolve\*.gurtfx, conversion.cube
                                                          v
                                    Resolve effect (ofx_plugin/) reads them when you press Load
```

- The whole-picture part of a grade is one 33-point LUT: I-Log conversion, auto match, then the look. The preview, LUT files, exports and effect all use the same math. Tests hold the plugin to the engine within 0.0001, for every look and slider.
- Working space is display-referred Rec.709, gamma 2.4, full-range RGB floats. The Ace Pro 2 writes 8-bit full-range HEVC with no color tags. Range comes from the pixel format and untagged HD is read with the Rec.709 matrix; FFmpeg alone would guess Rec.601.
- `looks.json` is the only list of looks. `tools/gen_looks.py` turns it into the plugin's table.
- Exports stream through FFmpeg in 16-bit with tetrahedral interpolation. Encoders are tried in order AMD, NVIDIA, Intel, CPU, each with a real test encode.
- No network port. The app can only reach GitHub, to check for new releases. Footage never leaves the PC. The plugin only reads two small files.

## Order of a grade
1. I-Log to Rec.709: Insta360's own LUT when added, otherwise `estimated_ilog`, a 12-number curve and matrix fitted to it. The estimate is within 1.5/255 on greys and about 3/255 on ordinary colors. Skipped for normal footage.
2. Auto match: black level, per-channel gain and middle tones, measured per clip. Each part can be switched off.
3. Director nudge: at most 14 exposure, 6 temperature and 4 tint, so neighboring clips agree.
4. Exposure, temperature, tint, contrast, highlights, shadows, whites, blacks. Exposure and contrast act mostly on brightness, so colors don't swing.
5. The look at its strength, then saturation with a soft limit that keeps hue.
6. Baked to 33 points. Exports apply it in 16-bit and dither once, when going to 8 bits.

## Masks, detail and vignette
A mask has its own sliders, added to the clip's and baked to a second LUT. A pixel is `global + sum(weight * (mask LUT - global))`, so masks never leave seams and two scenes can be mixed by mixing their numbers. Then comes detail (a fast guided filter, with small changes and noise left alone) and the vignette.

That math exists three times and tests hold them together: `spatial.py` is the readable reference, `native/gurt_core.h` runs exports and the Resolve effect, `app/src/gl.ts` runs the preview. `tests/ui_v3.js` compares the preview on screen with the export renderer.

Positions are in height units: x times the aspect ratio, y from the top. A mask's drawn shape is its first keyframe. Tracked motion fills in between keyframes and drift is spread evenly, so a correction never makes it jump.

- `track.py`: appearance (color counts most) finds the thing, texture points place it. A texture match that doesn't look like what was marked is thrown out. Confidence under 0.35 counts as lost. The horizon tracker feeds sky and road masks.
- `scenes.py`: finds lasting changes in light and checks cuts at full frame rate, so a head turn isn't a scene.
- `subjects.py`: two small open models on the processor, FCN-ResNet50 to find and EfficientSAM to trace clicks.
- `plan.py`: turns a clip's grades, scenes and tracks into the numbers for one frame.
- `storage.py`: playback copies, limited by size and age. It only deletes files it named itself.
- `resolve.py`: writes mask shapes and motion for the effect, which bakes the mask colors from its own live sliders.

## Gurt Director
`director.py`. Every clip is sampled, graded with a candidate look and summarized by brightness, contrast, color balance and saturation. A shared look is chosen by its scene scores across the whole ride. Each clip is then nudged toward the ride's middle, within the limits above and less between day, indoor and night. The 0 to 100 match score is the average distance between neighbors in the same light, before and after. It measures evenness, not taste.

Automatic grades stay constant through a scene. A grade that chases every change pumps visibly when the camera turns from sky to ground. Even out light only follows a slow curve, and only when asked.

## App state
`store.ts` holds everything. An undo step stores before and after for every clip it touched, so one Ctrl+Z reverses a batch. Autosave runs 0.7 seconds after a change; a flag file left behind means the last run crashed. Projects are JSON with a `.backup` beside them.

## Build
Needs Node 20+, Python 3.11+ with NumPy, OpenCV, onnxruntime, imageio-ffmpeg and pytest, and MinGW-w64.

```
ofx_plugin/build.sh              # Resolve effect
native/build.sh                  # export renderer
python tools/get_models.py       # subject finder models, checked by fingerprint
python tools/prepare_windows.py  # bundled Python, FFmpeg, model
python -m pytest tests           # the plugin test needs Wine on Linux
cd app && npm ci && npm run installer
```
On Linux the installer step needs 32-bit and 64-bit Wine.

## Choices that differ from the original brief
- CUDA is NVIDIA-only. The scene model uses DirectML, which works on AMD, and exports use AMD's encoder.
- Version 3 needs OpenCV for tracking, and version 2 did not have it.
- The effect installs to `Common Files\OFX\Plugins`, the standard OpenFX folder.
- Insta360 publishes no 8-bit I-Log curve, so its LUT is imported rather than bundled.
