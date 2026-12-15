# Implementation & validation report

## Verified in this environment (Linux sandbox, CPU only)
* `best.pt` loads once; verified raw metadata is `{0 loaded_basket, 1 empty_basket}`. The loader normalizes class 1 to the operational `unloaded_basket` label and rejects unsupported classes such as `crane_hook`.
* `pytest`: 28 tests pass (zone geometry, state machine, API, persistence, Excel, upload rules, camera disconnect, real-model detection on the sample clip).
* Frontend `npm run build` succeeds.
* Real sample video (150 s, 1918x1028) processed end-to-end through the HTTP API: chunked upload -> zones -> analysis (748 frames at 5 fps, ~7 fps on CPU) -> annotated video -> Excel. Output in `sample_data/test_output/`.
* Streamed upload of a 458 MB file: server memory flat (~329 -> 330 MB incl. the loaded model). A 763 MB attempt hit the sandbox's disk limit and the server correctly returned an error and rolled the chunk back.
* A camera that cannot be reached reports DISCONNECTED (credentials not echoed) and a second live session on the same camera is refused.

## What the sample video does and does not show
* One loaded basket sits in Drain Tank 1 from the first frame to ~24 s; a crane lifts a basket out around 24-28 s and carries it toward the VIP area, and a loaded basket is detected in that spot again from ~30 s.
* No loaded basket enters VIP, so **no batch is created** and one `LOADED_BASKET_NOT_STARTED_IN_FIRST_ZONE` anomaly is logged. This is the intended behaviour, but it means **VIP, Drain 2 and Cold Water entry/exit, total duration, COMPLETED status and multi-batch tracking could NOT be validated on real footage.** Those paths are covered only by synthetic-detection tests.
* Model issue to review: the lifted basket (visibly carrying parts) is labelled `empty_basket` (conf 0.75-0.92) for the whole lift. A *new* loaded basket lifted and labelled empty would not start a batch. (A basket already bound to a batch keeps being followed through class flicker.) Your dataset has only 9 original empty-basket frames; more lifted-basket examples would help. I did not retrain.
* The recording includes a Windows Media Player window around the CCTV image; draw zones on frames from the actual video as uploaded.

## Known limitations
* Zone polygons in `sample_data` are approximate and for testing only; you must draw/verify real zones.
* Time per frame on CPU is ~0.14 s; use a GPU or lower "Analysed FPS" for live RTSP.
* Live pause stops analysis (frames are skipped), it does not buffer. RTSP behaviour was only tested with an unreachable camera, not a real stream.
* PostgreSQL and Docker files are provided but not tested. Windows scripts were not run on Windows.
* Appearance re-association uses a simple colour histogram; ambiguous cases are flagged for review rather than resolved.
* The tracker is ByteTrack from Ultralytics 8.4.x; other versions may need a small change in `detection/detector.py`.
