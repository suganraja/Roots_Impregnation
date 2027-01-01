# RCPL Validation Report (31 Dec 2026)

Base: GitHub commit `c976e3c`. Original repo-la push edhum pannala. DB, best.pt, camera settings maathala.

## Test result
| Run | Passed | Failed | Skipped |
|---|---|---|---|
| Munnadi | 246 | 23 | 2 (+57 errors: torch/ultralytics missing) |
| Munnadi (torch/YOLO stub) | 246 | 23 | 2 |
| Ippo (torch/YOLO stub) | 257 | 16 | 2 |

**Mukkiyam:** test machine-la GPU/torch illa. torch, ultralytics ku **dummy stub** use panninen.
So YOLO detection accuracy, ByteTrack, real camera **test aagala**. Kela "TEST VERIFIED" na logic mattum.
Meedhi 16 fail ellaame fix-ku munnadiyum fail aanadhu. Ovvonnaiyum muzhusa analyse pannala
(sila stub/Linux/pazhaya fake object kaaranam; sila real bug-a irukkalaam).

## Ippo fix pannadhu
1. VIP-la 2nd basket (ore colour, ore idam) 1st basket ID-ye eduthukkum bug. Ippo zone-ku veliya irundhu nagandhu vandha track-ku pudhu Basket ID.
2. Ore colour baskets drain/wash-ku pogum bodhu review-la maatturadhu: ore oru basket mattum transit-la irundha process order vechu assign.
3. Wash route: Z4->Z5, Z6->Z7 (unga pudhu spec). Pazhaya "any mix" venumna `backend/.env`-la `WASH_ROUTE_PAIRED=false`.

## 29 rules
Status: TV = IMPLEMENTED + TEST VERIFIED, NLV = IMPLEMENTED + NOT LIVE VERIFIED, P = PARTIALLY, NI = NOT IMPLEMENTED

| # | Rule | Status | Note |
|---|---|---|---|
|1|Objective|P|Keezhe ulla P items mudiyanum|
|2|Camera/zone map|TV|5 camera, 7 zone|
|3|YOLO detection|NLV|Class rules code-la irukku; real model run aagala|
|4|Live frame pipeline|P|Camera worker test-la water part fail|
|5|Local vs Global ID|TV|Simulated detections|
|6|Z1 batch + 2 IDs|TV|Fix 1. Limit: basket polygon veliya theriyaama mela irundhu vandha review/same ID aagalaam|
|7|Strict LIFO|TV|Last in -> Z2|
|8|Drain timers|TV||
|9|Wash sequence|TV|Fix 3|
|10|Entry confirmation|TV|80%, 2 sec|
|11|Exit confirmation|TV|Flicker/occlusion tests|
|12|Cross-camera identity|P|Rendu basket orey neram transit-na review varum; real cameras test illa|
|13|Occlusion/lost|NLV|Simulated mattum|
|14|Re-entry|TV||
|15|Batch completion|TV|Rendu basket-um mudinjaa|
|16|Capacity|TV||
|17|Timers|TV|Duration limit values neenga kudukkanum|
|18|Status/alerts|P|PROCESS_VIOLATION, CAPACITY_VIOLATION status names illa (events vera peyar-la)|
|19|Database|NLV|Production DB thodala|
|20|Live dashboard 10 columns|NLV|Columns code-la sariya irukku; browser-la paakala|
|21|Evidence|P|Evidence path + missing file tests fail|
|22|Reports PDF/XLSX/CSV|P|Export routes irukku; reports summary test fail|
|23|Live = Video same logic|P|Video Analysis thani tracker (ManualVideoTracker); indha fixes adhukku pogala|
|24|Water AI isolated|P|Worker water test fail|
|25|Performance/reconnect|NLV|Real 5 cameras illa|
|26|End-to-end flow|P|Simulated path mattum|
|27|20 acceptance tests|P|20-um one-to-one-a run pannala|
|28|Detection != completion|NLV|Code-la thani stages|
|29|Validation deliverables|P|Camera screenshots illa (camera access illa)|

"TV" rows existing tests + 4 pudhu tests adippadaiyil; ovvoru rule-ayum line by line code review pannala.

## Modified files
- backend/app/services/global_live_coordinator.py
- backend/app/services/process_rules.py
- backend/app/core/config.py
- backend/tests/test_process_rules.py (mix test ippo setting off panni run aagum)
- backend/tests/test_spec_identity_rules.py (pudhusu)

## Meedhi fail aana tests
- tests/test_api.py::test_health_model_and_classes
- tests/test_api.py::test_unreachable_camera_reports_disconnected_and_can_be_stopped
- tests/test_camera_worker_runtime_e2e.py::test_real_camera_worker_runtime_path_from_frame_to_report
- tests/test_evidence_and_water.py::test_water_config_writes_audit_log_and_evidence_handles_missing_file_and_queue_full
- tests/test_evidence_and_water.py::test_hd_original_jpeg_quality_and_device_fallback
- tests/test_evidence_pipeline.py::test_nested_unique_filename_match_and_ambiguous_match_rejection
- tests/test_extended_api.py::test_reports_and_shift_mapping
- tests/test_extended_api.py::test_notifications_from_real_events_and_read_state
- tests/test_extended_api.py::test_connection_is_honest
- tests/test_global_live_runtime_pipeline.py::test_six_hour_handoff_requires_active_persisted_visit_and_blocks_stale_or_closed
- tests/test_global_live_runtime_pipeline.py::test_full_runtime_pipeline_worker_to_persistence
- tests/test_memory_video_analysis.py::test_memory_video_upload_analyze_report_progress_and_exports
- tests/test_memory_video_analysis.py::test_memory_video_cancel_timeout_disconnect_and_concurrency
- tests/test_model_and_video.py::test_model_loads_once_and_has_expected_classes
- tests/test_video_zone_tracking.py::test_end_to_end_manual_zones_upload_and_exports
- tests/test_video_zone_tracking.py::test_more_than_60_detection_events_processes_to_eof_and_ignores_outside_zones
