"""What each camera's footage needs. Adding a camera means adding an entry here, plus its transform and tests.

Only the Ace Pro 2 has been measured. Nothing here is guessed for cameras nobody has tested: other log footage needs its
maker's own LUT, and says so.
"""
PROFILES = {
    "ace-pro-2-ilog": {"name": "Insta360 Ace Pro 2, I-Log", "mode": "log", "gamut": "Insta360 I-Log, no public definition", "transfer": "I-Log, no public definition", "bits": [8], "range": "full, untagged",
                       "formats": ["mp4", "insv", "mov"], "transform": "Insta360's own LUT if added, otherwise an estimate fitted to it", "limits": ["8-bit, so extreme grades can show stripes in skies", "The estimate is about 3 levels off on ordinary colors"], "tested": True},
    "rec709": {"name": "Normal color (Rec.709)", "mode": "std", "gamut": "Rec.709", "transfer": "Rec.709, gamma 2.4 display", "bits": [8, 10], "range": "from the file's tags", "formats": ["mp4", "mov", "mkv", "avi", "webm", "mts", "m4v"],
               "transform": "none", "limits": ["HDR and Dolby Vision aren't supported"], "tested": True},
    "user-lut": {"name": "Another log camera, with its maker's LUT", "mode": "log", "gamut": "whatever the LUT expects", "transfer": "whatever the LUT expects", "bits": [8, 10], "range": "from the file's tags", "formats": ["mp4", "mov"],
                 "transform": "the 3D LUT you add in place of Insta360's", "limits": ["Automatic log detection and the sky mask were tuned on I-Log"], "tested": False},
}
