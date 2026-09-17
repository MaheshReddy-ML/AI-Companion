# Microsoft Rocketbox conversational motions

38 unmodified VRMA conversions from Hanami, revision `6787685c8d40e4e79bffbb0d389b478f32ef88d6`.
Original animations: Microsoft Rocketbox, MIT, copyright Microsoft Corporation.
See LICENSE.txt and UPSTREAM-NOTICE.md for license and conversion details.
Each manifest entry records the original FBX, pinned download URL and SHA-256.

Source: https://github.com/microsoft/Microsoft-Rocketbox/tree/0943055db6ec570bcef9f2c8b41c9e5467c808f9
Conversions: https://github.com/Undi95/Hanami/tree/6787685c8d40e4e79bffbb0d389b478f32ef88d6/vrma

Rocketbox gestures use a Rocketbox base pose. Family changes crossfade the whole
owned pose; an Overte resting arm pose is never overlaid on a Rocketbox gesture.
Root translation, eyes and expressions remain owned by the application.

Reproduce: `python3 scripts/import_rocketbox_vrma.py` then `python3 scripts/build_meet_vrma.py`.
