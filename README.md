# Gurt Color

Fast color grading for Insta360 Ace Pro 2 footage on Windows, with an effect for DaVinci Resolve (free or Studio).

## Install
1. Close DaVinci Resolve.
2. Run `GurtColor-Setup-3.0.0.exe`. Windows may warn that the publisher is unknown because the installer isn't signed: choose More info, Run anyway.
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
| Match a reference | Starts from the finished look closest to your screenshot, photo or clip, then moves the sliders toward it. It's a close guess, not a copy |
| Copy this exact grade | Same look and sliders everywhere. Each clip keeps its own exposure and color fixes |

One clip at a time works too: pick a look, move the sliders, double-click one to reset it. Drag across the picture to compare and hold **B** for the original. Press **?** for every shortcut. Select several clips with Ctrl or Shift and the sliders change all of them.

## Grade one part of the picture
Open **Areas**. **Find subjects** looks for the bike, riders and vehicles, or press **Click it** and click on anything. Sky and Road follow the horizon by themselves. You can also draw an ellipse, rectangle or outline, or paint.

To make a mask follow something, press **Track it**. Green on the timeline means it held on, red means it lost it and the mask fades out there. Go to a red spot, drag the mask back, and it carries on from there.

## Scenes and parts
Open **Scenes** and press **Find scene changes** when a clip goes from sun to shade. Each scene gets its own exposure and color fixes and shares the look until you change it. **Start here** and **End here** (I and O) mark parts to keep, and export saves each part as its own file.

## Layered looks
**Gurt First Ride Pro** (street, low sun), **Gurt Trail Pro** (dirt) and **Gurt Trail Rich** (dirt, darker and warmer) also bring masks, detail and a vignette. Pick a version for the light under the look. New clips arrive with one already on when it suits the place. Everything they add can be changed or switched off. A saved LUT holds only color, so the app tells you what it leaves out.

**Projects** save the clip list, grades and approvals, never your footage. Work is also kept automatically and comes back after a crash. If clips moved, press **Find them** and choose the folder.

**My looks**: save, rename, duplicate, star and share looks as `.gurtlook` files, or import any 3D `.cube` LUT as a look. An imported LUT must be made for normal Rec.709 color, not for log.

A saved LUT already includes the I-Log conversion, so don't convert twice.

## Resolve
If clips import as sound only, free Resolve on Windows can't read their H.265 video. Use **Export, For Resolve** to make ungraded H.264 copies and import those.

1. In Gurt Color, press **Send to Resolve**.
2. On Resolve's Color page, open Effects, find **Gurt Color** and drag it onto a clean node.
3. Press **Load from Gurt Color**. Every setting stays editable.
4. If the timeline clip was trimmed, set **Clip starts at** under Masks from Gurt Color to where it begins in the original video, in seconds. Turn on **Show where they are** to check the masks line up, then turn it off.

Scenes and light smoothing stay in the app. Split the clip in Resolve and send each scene, or export from the app.

The effect also works alone: Auto balance, Next suggested look and all looks are built in.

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
- Tracking can lose things in fast head turns, heavy blur or when they leave the frame, and can jump to something that looks the same, like a second bike. Check the timeline.
- Find subjects misses some views, mostly looking straight down at a dirt bike's bars. Click it or draw an ellipse there.
- Sky and Road masks go by the horizon and color. Pale walls or bright gravel near the horizon can slip in.
- It marks parts and scenes but isn't a video editor. Parts export as separate files.
- Smooth playback uses a small copy made the first time you press play. That takes a while for long clips, unless the camera's matching `LRV_` file is in the same folder. Exports always use the original.
- The scene model recognizes objects, not lighting. Pixel measurements do most of the work and the model only nudges them.
- Exports with masks, detail or a vignette are slower than plain color, and the color step runs on the processor. The graphics card is used for the preview and for encoding.
- The effect runs on the processor inside Resolve. With masks and detail, turn on Render Cache for smooth playback.

See `docs/ARCHITECTURE.md` to build it.
