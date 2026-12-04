One controlled production trigger for the post/image/reel/Blogger recovery run.
This file is temporary and will be removed after verification.

Recovery mode code deployed; execute the controlled run now.

Blogger UI secret is now passed directly to the publisher job.

Force-due import fixed; rerun production now.

Recovery: asset push race fixed and Reel same-day fallback enabled.

Final Blogger selector and Reel date recovery fix.

Recovery now treats stale Reel status without a Reel file as eligible.

Blogger REST fallback is now enabled after UI failure.

Final Reel recovery uses today's scheduled ID prefix.

Repair stale R006 image and reset recycled-row downstream state.

Final date parsing fixes for Blogger and stale Reel recovery.

Social comment source isolation, mandatory post-specific images, Blogger duplicate cleanup, B2B LinkedIn, and Reel Telegram recovery fixes.

Blogger misdated-post cleanup and today-only publication guard.

Fix Blogger API service resource used by cleanup.

Final comment/review guardrails applied.

Final misdated Blogger cleanup title matching.

Remove known misdated Blogger legacy title once.

Log nearest READY slots when the daily row is not due.

Log today's row state for final scheduler diagnosis.

Final Reel recovery validates actual file existence before skipping regeneration.


- Reel recovery race/stale-file fix: 2026-10-06T20:24:42.688Z

- verification trigger


Reel full-sheet-range fix verification 2026-10-07



EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW
EMERGENCY_RUN_NOW


EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW 2026-10-07T14:59:50.452Z

EMERGENCY_RUN_NOW 1791385508821

EMERGENCY_RUN_NOW 1791386406686 - reel fallback test

EMERGENCY_RUN_NOW 1791386617731 - isolated reel and blogger repair

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW 1791387368862

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW 1791387721938

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW 1791388039092

EMERGENCY_RUN_NOW 1791388405009

EMERGENCY_RUN_NOW 1791388621996

EMERGENCY_RUN_NOW 1791388709844

EMERGENCY_RUN_NOW 1791388839495

EMERGENCY_RUN_NOW 1791389203537

EMERGENCY_RUN_NOW 1791389684882

EMERGENCY_RUN_NOW 1791389987014

EMERGENCY_RUN_NOW 1791390372035

EMERGENCY_RUN_NOW 1791390427196

EMERGENCY_RUN_NOW 1791390489723

EMERGENCY_RUN_NOW 1791390845629

EMERGENCY_RUN_NOW 1791390925811

EMERGENCY_RUN_NOW 1791391028377

EMERGENCY_RUN_NOW 1791391102472

EMERGENCY_RUN_NOW 1791391357582

EMERGENCY_RUN_NOW 1791391515572

REEL_REPAIR_TRIGGER 1791391804262


EMERGENCY_REEL_REPAIR


Final production recovery verification


EMERGENCY_REEL_REPAIR


Reel repair execution


Final Reel motion fallback verification


Final publishing verification


EMERGENCY_RUN_NOW


EMERGENCY_RUN_NOW image + blogger verification

Social non-blocking image + post-driven Reel visuals + slogan verification 2026-10-08


Continuous publishing + Reel TTS/image fallback verification 2026-10-08T11:22+03:00


RUN NOW


TTS normalization validation


Concurrency/idempotency verification


EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW

EMERGENCY_RUN_NOW

EMERGENCY_REEL_REPAIR

EMERGENCY_REEL_REPAIR

EMERGENCY_REEL_REPAIR

Reel render + post-derived image fix verification 2026-10-08

Reel stale Telegram lock fix verification 2026-10-08

Reel SAR concat fix verification 2026-10-08

Reel branding concat + Telegram flag fix verification 2026-10-08

Reel stale delivery lock resend fix verification 2026-10-08


Image contextual generation + non-cancelling workflow + exact Reel slogan verification 2026-10-08

Image syntax repair verification

Final verified image/reel runtime trigger 2026-10-08T17:35+03:00


Reel QA: natural voice speed + topic visuals + motion graphics + exact slogan 2026-10-08

EMERGENCY_RUN_NOW

Reel 180 seconds QA fix 2026-10-08


Emergency republish execution 2026-10-08T1791488435655


Image repair + republish verification 2026-10-08T1791488655593


Reused-image branding gate + final social image republish 2026-10-08T1791489191003


MANDATORY FRESH POST-DERIVED IMAGE GENERATION 2026-10-08T1791489621316


FINAL_IMAGE_MANDATORY_RUN 2026-10-08T1791489899522


Image provider limit fix trigger 2026-10-08T1791490302259


Explicit image repair run 2026-10-08T1791490468598

POST_DERIVED_VISUAL_SCENE_RUN 2026-10-08

PRODUCTION_QUALITY_FIX 2026-10-09

PRODUCTION_QUALITY_FIX 2026-10-09 final-pass

PRODUCTION_QUALITY_FIX final QA gate 2026-10-09


PRODUCTION_QUALITY_FIX final image-context + non-blocking publication validation — 2026-10-09
Commit message: `PRODUCTION_QUALITY_FIX`
Reason: validate current image-context restoration, fixed RTL brand overlay, and text-only publication fallback if image generation fails.


2026-10-09 recovery: run today's missing social publishing slot without deleting or republishing any existing social post IDs. Repair the failed Reel using the two-minute TTS limit.

Recovery directive 2026-12-04: retry the oldest failed/overdue unpublished legal-content row using the expanded multi-source research and Bing redirect unwrapping. Do not force-republish any already-published Facebook or LinkedIn content. Preserve precise legal citation verification.
Revision: 2026-12-04T11:32Z — rerun overdue failed queue after preserving generic gov.eg and administrative decision query coverage; no forced republishing.