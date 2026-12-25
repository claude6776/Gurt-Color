# Gurt Color

Fast color grading for Insta360 Ace Pro 2 footage on Windows, with an effect for DaVinci Resolve (free or Studio).

## Install
1. Close DaVinci Resolve.
2. Run `GurtColor-Setup-2.0.0.exe`. Windows may warn that the publisher is unknown because the installer isn't signed: choose More info, Run anyway.
3. Download the Ace Pro 2 I-Log LUT from Insta360's site and open Gurt Color. It finds the LUT in Downloads and offers to use it. Without it the app uses a close estimate.

## Update
Click **Update** at the bottom left when it appears, then **Restart to update**. Close Resolve first so its effect can be replaced too. Installers are also on the [Releases page](https://github.com/claude6776/Gurt-Color/releases).

## Grade a ride
1. Add clips, a folder, or drop them in.
2. Press **Grade my ride**. Gurt Director reads every clip, picks a look and evens out brightness and color between them.
3. Check the **Review** page. Approve what you like and adjust the rest. Approved clips are left alone if you grade again.
4. Press **Export ride**. You can keep grading while it runs.

| How to grade the ride | What it does |
| --- | --- |
| One look for the ride | The look that suits the whole ride, then small per-clip nudges |
| Best look per scene | Clips from the same light share a look |
| Match the clip I'm on | Spreads that clip's look and nudges the rest toward it |
| Match a reference | A screenshot, photo or clip sets the look. It's a close guess, not a copy |
| Copy this exact grade | Same look and sliders everywhere. Each clip keeps its own exposure and color fixes |

One clip at a time works too: pick a look, move the sliders, double-click one to reset it. Drag across the picture to compare and hold **B** for the original. Press **?** for every shortcut. Select several clips with Ctrl or Shift and the sliders change all of them.

**Projects** save the clip list, grades and approvals, never your footage. Work is also kept automatically and comes back after a crash. If clips moved, press **Find them** and choose the folder.

**My looks**: save, rename, duplicate, star and share looks as `.gurtlook` files, or import any 3D `.cube` LUT as a look. An imported LUT must be made for normal Rec.709 color, not for log.

A saved LUT already includes the I-Log conversion, so don't convert twice.

## Resolve
If clips import as sound only, free Resolve on Windows can't read their H.265 video. Use **Export, For Resolve** to make ungraded H.264 copies and import those.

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
| Reporting a problem | Press **Copy diagnostics** at the bottom left. It holds no footage or file names |
| Export says CPU | Your graphics driver couldn't encode it. Update the AMD driver. The export is still correct |
| Playback lags in Resolve | Playback, Render Cache, Smart |

## Limits
- The Ace Pro 2 records 8-bit I-Log, so extreme grades can band in smooth skies. The app warns you.
- Resolve's free version doesn't allow custom docked panels, so this uses an OpenFX effect.
- One grade covers a whole clip. If the light changes a lot during it, the app says so. Split the clip to grade each part.
- Smooth playback uses a small copy made the first time you press play. That takes a while for long clips, unless the camera's matching `LRV_` file is in the same folder. Exports always use the original.
- The scene model recognizes objects, not lighting. Pixel measurements do most of the work and the model only nudges them.
- The effect runs on the CPU inside Resolve.

See `docs/ARCHITECTURE.md` to build it.
