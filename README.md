# Gurt Color

Fast color grading for Insta360 Ace Pro 2 footage on Windows, with an effect for DaVinci Resolve (free or Studio).

## Install
1. Close DaVinci Resolve.
2. Run `GurtColor-Setup-1.3.0.exe`. Windows may warn that the publisher is unknown because the installer isn't signed: choose More info, Run anyway.
3. Open Gurt Color and click **Add Insta360's I-Log LUT**. Download the Ace Pro 2 I-Log LUT from Insta360's site first. Until you add it, the app uses an estimate.

## Update
Click **Update** at the bottom left when it appears, then **Restart to update**. Close Resolve first so its effect can be replaced too. Installers are also on the [Releases page](https://github.com/claude6776/Gurt-Color/releases).

## Grade
1. Add clips or a folder, or drop them in.
2. Press **Scan scene**, or pick a look. Drag across the picture to compare. Hold **B** to see the original.
3. Adjust the sliders. Double-click one to reset it. Ctrl+Z undoes.
4. **Use this look on all clips** copies the look. Each clip keeps its own exposure and color match.
5. **Export video**, or **Save LUT** for another editor. A saved LUT already includes the I-Log conversion, so don't convert twice.

## Resolve
If clips import as sound only, free Resolve on Windows can't read their H.265 video. Use **Export video, For Resolve** to make ungraded H.264 copies and import those.

1. In Gurt Color, press **Send to Resolve**.
2. On Resolve's Color page, open Effects, find **Gurt Color** and drag it onto a clean node.
3. Press **Load from Gurt Color**. Every setting stays editable.

The effect also works alone: Auto balance, Next suggested look and all 16 looks are built in.

## If something's wrong
| Problem | Try |
| --- | --- |
| Effect missing in Resolve | Close Resolve, delete `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\OFXPluginCacheV2.xml`, open Resolve again |
| Colors far too strong | The clip is being converted twice. Remove other I-Log LUTs or conversions |
| Clip refused as HDR | Record in I-Log or a normal color mode. HDR isn't supported |
| Export says CPU | Your graphics driver couldn't encode it. Update the AMD driver. The export is still correct |
| Playback lags in Resolve | Playback, Render Cache, Smart |

## Limits
- The Ace Pro 2 records 8-bit I-Log, so extreme grades can band in smooth skies. The app warns you.
- Resolve's free version doesn't allow custom docked panels, so this uses an OpenFX effect.
- The scene model recognizes objects, not lighting. Pixel measurements do most of the work and the model only nudges them.
- The effect runs on the CPU inside Resolve.

See `docs/ARCHITECTURE.md` to build it.
