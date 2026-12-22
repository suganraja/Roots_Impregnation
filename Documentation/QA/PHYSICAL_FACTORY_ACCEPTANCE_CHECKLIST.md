# RCPL Impregnation Control System — Physical Camera & PLC Factory Acceptance Test (FAT) Checklist

**Hardware Status:** `NOT VERIFIED — FACTORY ACCEPTANCE TEST REQUIRED`
**Execution Guide & Templates:** See `Documentation/QA/PHYSICAL_FACTORY_ACCEPTANCE_EXECUTION_GUIDE.md` for safe execution procedures, event contract reconciliation, and evidence templates (Templates A–J).
**Instructions:** To be executed and signed off only by an authorized factory engineer on live plant hardware. Do not mark any item `PASS` without physical test evidence.

| Test ID | Test Description | Preconditions | Procedure | Expected Result | Actual Result | Evidence Ref | Status | Tester | Date/Time | Sign-Off |
|---|---|---|---|---|---|---|---|---|---|---|
| FAT-01 | Camera connectivity verification (CAM-01..CAM-05) | Plant cameras powered and on VLAN | Test each camera in isolated verification & isolated `/camera` UI | All 5 cameras report ONLINE | All 5 cameras (`192.168.*.*:80`) PASS TCP, ONVIF auth, RTSP, and isolated `/camera` `ONLINE` | `ACTUAL_FACTORY_CAMERA_VERIFICATION_REPORT.md` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) | Operator + Isolated E2E | 2026-12-22 | Pending plant sign-off |
| FAT-02 | Verified live-frame reception | FAT-01 passed | Capture 2 consecutive frames & verify `/live` `StreamImg` refresh | Fresh frames arrive within timeout | All 5 cameras returned fresh `2560x1440` (preview `640x360`) frames & advancing `/live` timestamps | `ACTUAL_FACTORY_CAMERA_VERIFICATION_REPORT.md` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) | Operator + Isolated E2E | 2026-12-22 | Pending plant sign-off |
| FAT-03 | Camera-to-zone mapping verification | FAT-02 passed | Verify physical tank coverage: CAM-01(Z1,Z2), CAM-02(Z3), CAM-03(Z4), CAM-04(Z5), CAM-05(Z6,Z7). Do not start FAT-04 until FAT-03 is recorded. | Exact 1:1 physical zone ownership confirmed | All 5 cameras (CAM-01..CAM-05): NOT TESTED (isolated preview only; physical mapping not verified) | — | Not Tested | — | — | Pending |
| FAT-04 | Zone polygon and entry/exit verification | Polygons saved in Zone & Tank Setup | Move test basket into/out of each polygon | Entry/exit triggers at configured thresholds | — | — | Not Tested | — | — | — |
| FAT-05 | Basket detection verification | YOLO model loaded | Place loaded & unloaded baskets in view | `loaded_basket` / `unloaded_basket` detected; `crane_hook` ignored | — | — | Not Tested | — | — | — |
| FAT-06 | Global Basket ID continuity across cameras | FAT-05 passed | Move basket from CAM-01 to CAM-02/03/04/05 | Global Basket ID persists across handoff | — | — | Not Tested | — | — | — |
| FAT-07 | Confirmed zone entry and exit event verification | FAT-06 passed | Complete tank entry & exit | Only confirmed `ZONE_ENTER`/`ZONE_EXIT` recorded | — | — | Not Tested | — | — | — |
| FAT-08 | Independent visit and re-entry tracking | FAT-07 passed | Re-enter same zone with same basket | New visit (`2nd Entry`) created; `1st Entry` preserved | — | — | Not Tested | — | — | — |
| FAT-09 | VIP Tank LIFO verification | 2 baskets in Z1 | Exit 2nd basket first, then 1st basket | LIFO order enforced without violation | — | — | Not Tested | — | — | — |
| FAT-10 | Zone capacity verification | Z1=2, Z2–Z7=1 | Attempt exceeding zone capacity | Excess entry rejected (`CAPACITY_REJECTED` / `TRANSITION_REJECTED`) | — | — | Not Tested | — | — | — |
| FAT-11 | `TARGET_ZONE_FULL` (`TRANSITION_REJECTED`) verification | Target zone occupied | Route basket to occupied zone | `TRANSITION_REJECTED` (spec: `TARGET_ZONE_FULL`) recorded | — | — | Not Tested | — | — | — |
| FAT-12 | `VIP_LIFO_ORDER_NOT_SATISFIED` (`Z1_LIFO_VIOLATION`) verification | 2 baskets in Z1 | Exit 1st basket before 2nd basket | `Z1_LIFO_VIOLATION` (spec: `VIP_LIFO_ORDER_NOT_SATISFIED`) & `LIFO_HOLD` latched | — | — | Not Tested | — | — | — |
| FAT-13 | Ten-minute duration & overdue alert verification | Open visit active | Keep basket in tank > 10 minutes | Status transitions to Limit Reached / Overdue | — | — | Not Tested | — | — | — |
| FAT-14 | PLC connectivity verification | PLC driver installed & configured | Test machine connection in Machine Connection | Machine status reports ONLINE | — | — | Not Tested | — | — | — |
| FAT-15 | PLC input/output signal verification | FAT-14 passed | Trigger test I/O signals on PLC | Telemetry values match physical PLC state | — | — | Not Tested | — | — | — |
| FAT-16 | Communication-loss and recovery testing | FAT-14 passed | Disconnect PLC network cable, then reconnect | Status goes DISCONNECTED, recovers on reconnect | — | — | Not Tested | — | — | — |
| FAT-17 | Camera disconnect and reconnect testing | FAT-02 passed | Disconnect camera stream, then restore | Status goes RECONNECTING/OFFLINE, recovers | — | — | Not Tested | — | — | — |
| FAT-18 | Event logging and audit history verification | FAT-07..17 executed | Inspect Audit Logs & Basket Events | Append-only audit & event records match | — | — | Not Tested | — | — | — |
| FAT-19 | Batch and Basket report generation verification | FAT-07..09 executed | Generate Batch & Basket PDF/XLSX/CSV | Reports match physical run with RCPL Letter Pad | — | — | Not Tested | — | — | — |
| FAT-20 | Final authorized operator sign-off | FAT-01..19 completed | Review all evidence & sign below | Authorized plant sign-off recorded | — | — | Not Tested | — | — | — |
