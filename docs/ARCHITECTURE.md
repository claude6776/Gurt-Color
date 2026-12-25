# How it fits together

```
Electron app (app/) --JSON lines over stdin/stdout--> Python engine (engine/) --> FFmpeg
      |                                                   |
      | WebGL preview of the baked LUT                    | writes %APPDATA%\Gurt Color\resolve_grade.txt, conversion.cube
                                                          v
                                    Resolve effect (ofx_plugin/) reads them when you press Load
```

- One grade is one 33-point LUT: I-Log conversion, auto match, then the look. The preview, LUT files, exports and effect all use the same math. Tests hold the plugin to the engine within 0.00002.
- Working space is display-referred Rec.709, gamma 2.4, full-range RGB floats. Untagged HD video is treated as Rec.709 limited range.
- `looks.json` is the only list of looks. `tools/gen_looks.py` turns it into the plugin's table.
- Exports stream through FFmpeg in float with tetrahedral interpolation. Encoders are tried in order AMD, NVIDIA, Intel, CPU, each with a real test encode.
- No network port. The app can only reach GitHub, to check for new releases. Footage never leaves the PC. The plugin only reads two small files.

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
