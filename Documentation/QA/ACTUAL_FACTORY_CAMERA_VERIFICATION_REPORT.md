# RCPL Impregnation Control System — Actual Factory Camera Verification Report

**Verification Date:** 2026-12-22
**Isolated Run Evidence:** `C:\Users\pc\.gemini\antigravity\brain\69c84b13-0ab7-4321-8a56-d28e77842cc5\scratch\camera_fat_isolated\run_ivc3x7ta\cam_fat.db` (`CAM-01`–`CAM-05`, masked `192.168.*.*:80`)
**Isolated App E2E Evidence:** [FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md](file:///c:/Users/pc/Documents/ROOTS/Roots_Impregnation/Documentation/QA/FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md) (`scratch/camera_e2e_isolated/cam_e2e.db`, `127.0.0.1:8001` + `127.0.0.1:5174`)
**Software Status:** **SOFTWARE VERIFIED**
**Isolated Camera & App Integration Status:** **PASS (5/5 cameras ONLINE/CONNECTED in isolated Camera Management & Global LIVE; Production port 8000 NOT TESTED)**

---

## 1. Safety & Scope Clarification
- `ONLINE` and `PASS` below refer strictly to **isolated read-only camera verification** (`verify_factory_cameras_isolated.py`) using `CameraStreamSession.snapshot()` against the five actual factory cameras (`192.168.*.*:80`).
- **Production Application Integration (`port 8000` / `RCPL_FULL.db`):** **NOT VERIFIED** — production DB (`backend/data/RCPL_FULL.db`), WAL/SHM, port `8000`, `frontend/dist`, and physical camera/PLC settings were **not** accessed or modified.
- **Latency Observation:** Measured end-to-end isolated verification latencies (TCP connect + ONVIF discovery + RTSP open + 2 consecutive frames) ranged from **2296.6 ms to 3244.6 ms** (~2.3 to 3.2 seconds).

---

## 2. Camera Verification Matrix (CAM-01 to CAM-05)

| Camera | Network | Authentication | Actual Stream | Fresh Frames | Resolution | Latency | Application Status | Evidence | Result |
|---|---|---|---|---|---|---|---|---|---|
| CAM-01 | PASS (`192.168.*.*:80`) | PASS (ONVIF/RTSP) | PASS | YES (2 consecutive frames differ) | 2560x1440 | 3244.6 ms | Isolated `/camera` & `/live`: `ONLINE` (`640x360`) | `run_ivc3x7ta/cam_fat.db` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) |
| CAM-02 | PASS (`192.168.*.*:80`) | PASS (ONVIF/RTSP) | PASS | YES (2 consecutive frames differ) | 2560x1440 | 2447.6 ms | Isolated `/camera` & `/live`: `ONLINE` (`640x360`) | `run_ivc3x7ta/cam_fat.db` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) |
| CAM-03 | PASS (`192.168.*.*:80`) | PASS (ONVIF/RTSP) | PASS | YES (2 consecutive frames differ) | 2560x1440 | 2611.9 ms | Isolated `/camera` & `/live`: `ONLINE` (`640x360`) | `run_ivc3x7ta/cam_fat.db` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) |
| CAM-04 | PASS (`192.168.*.*:80`) | PASS (ONVIF/RTSP) | PASS | YES (2 consecutive frames differ) | 2560x1440 | 2296.6 ms | Isolated `/camera` & `/live`: `ONLINE` (`640x360`) | `run_ivc3x7ta/cam_fat.db` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) |
| CAM-05 | PASS (`192.168.*.*:80`) | PASS (ONVIF/RTSP) | PASS | YES (2 consecutive frames differ) | 2560x1440 | 2453.8 ms | Isolated `/camera` & `/live`: `ONLINE` (`640x360`) | `run_ivc3x7ta/cam_fat.db` & `FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md` | **PASS** (Isolated) |

---

## 3. Physical Camera-to-Tank Mapping Status (FAT-03)

1. **Isolated camera connectivity and preview verification:** **PASS** (see Section 2 and [FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md](file:///c:/Users/pc/Documents/ROOTS/Roots_Impregnation/Documentation/QA/FACTORY_CAMERA_APPLICATION_INTEGRATION_E2E.md)).
2. **Physical camera-to-tank mapping (`FAT-03`):** **NOT TESTED** — Configured zone labels in UI/database do **not** constitute physical tank-mapping proof.
3. **Engineer verification:** **PENDING** (physical floor evidence/screenshots not available).

| Camera | Configured Zones | Physical Mapping Status (`FAT-03`) | Engineer Verification |
|---|---|---|---|
| CAM-01 | Z1 VIP Tank, Z2 Drain Tank 1 | **NOT TESTED** | Pending |
| CAM-02 | Z3 Drain Tank 2 | **NOT TESTED** | Pending |
| CAM-03 | Z4 Cold Water 1 | **NOT TESTED** | Pending |
| CAM-04 | Z5 Hot Water 1 | **NOT TESTED** | Pending |
| CAM-05 | Z6 Cold Water 2, Z7 Hot Water 2 | **NOT TESTED** | Pending |

> **Gate:** Do not begin `FAT-04` until `FAT-03` physical verification is executed and recorded by an authorized factory engineer. Keep `FAT-03` through `FAT-20` `Not Tested` until plant-floor evidence is obtained.
