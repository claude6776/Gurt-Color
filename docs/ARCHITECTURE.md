# How it fits together

```
Electron app (app/) --JSON lines over stdin/stdout--> Python engine (engine/) --> FFmpeg
      |                                                   |
      | WebGL preview of the baked LUT                    | writes %APPDATA%\Gurt Color\resolve_grade.txt, conversion.cube
                                                          v
                                    Resolve effect (ofx_plugin/) reads them when you press Load
```

- One grade is one 33-point LUT: I-Log conversion, auto match, then the look. The preview, LUT files, exports and effect all use the same math. Tests hold the plugin to the engine within 0.0001, for every look and slider.
- Working space is display-referred Rec.709, gamma 2.4, full-range RGB floats. The Ace Pro 2 writes 8-bit full-range HEVC with no color tags. Range comes from the pixel format and untagged HD is read with the Rec.709 matrix; FFmpeg alone would guess Rec.601.
- `looks.json` is the only list of looks. `tools/gen_looks.py` turns it into the plugin's table.
- Exports stream through FFmpeg in float with tetrahedral interpolation. Encoders are tried in order AMD, NVIDIA, Intel, CPU, each with a real test encode.
- No network port. The app can only reach GitHub, to check for new releases. Footage never leaves the PC. The plugin only reads two small files.

## Order of a grade
1. I-Log to Rec.709: Insta360's own LUT when added, otherwise `estimated_ilog`, a 12-number curve and matrix fitted to it. The estimate is within 1.5/255 on greys and about 3/255 on ordinary colors. Skipped for normal footage.
2. Auto match: black level, per-channel gain and middle tones, measured per clip. Each part can be switched off.
3. Director nudge: at most 14 exposure, 6 temperature and 4 tint, so neighboring clips agree.
4. Exposure, temperature, tint, contrast, highlights, shadows, whites, blacks. Exposure and contrast act mostly on brightness, so colors don't swing.
5. The look at its strength, then saturation with a soft limit that keeps hue.
6. Baked to 33 points. Exports apply it in float and dither once, when going to 8 or 10 bits.

## Gurt Director
`director.py`. Every clip is sampled, graded with a candidate look and summarized by brightness, contrast, color balance and saturation. A shared look is chosen by its scene scores across the whole ride. Each clip is then nudged toward the ride's middle, within the limits above and less between day, indoor and night. The 0 to 100 match score is the average distance between neighbors in the same light, before and after. It measures evenness, not taste.

Grades stay constant through a clip. A grade that changes over time pumps visibly when the camera turns from sky to ground, so clips with big light changes get a warning instead.

## App state
`store.ts` holds everything. An undo step stores before and after for every clip it touched, so one Ctrl+Z reverses a batch. Autosave runs 0.7 seconds after a change; a flag file left behind means the last run crashed. Projects are JSON with a `.backup` beside them.

## Build
Needs Node 20+, Python 3.11+ with NumPy, onnxruntime, imageio-ffmpeg and pytest, and MinGW-w64.

```
ofx_plugin/build.sh              # Resolve effect
python tools/prepare_windows.py  # bundled Python, FFmpeg, model
python -m pytest tests           # the plugin test needs Wine on Linux
cd app && npm ci && npm run installer
```
On Linux the installer step needs 32-bit and 64-bit Wine.

## Choices that differ from the original brief
- CUDA is NVIDIA-only. The scene model uses DirectML, which works on AMD, and exports use AMD's encoder.
- NumPy instead of OpenCV: nothing needed OpenCV, and it saves about 40 MB.
- The effect installs to `Common Files\OFX\Plugins`, the standard OpenFX folder.
- Insta360 publishes no 8-bit I-Log curve, so its LUT is imported rather than bundled.
