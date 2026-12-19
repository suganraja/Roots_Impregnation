# Feature matrix - 25 sidebar entries

Legend: **DONE** = implemented and covered by automated tests run in this build | **EXISTING** = carried over from your source bundle, not re-audited line by line here | **NEEDS RUNTIME CHECK** = needs your hardware / `best.pt` / real data | **NOT POSSIBLE YET** = needs information only the plant can provide.

| # | Sidebar item | Role access | Status | Notes |
|---|---|---|---|---|
| 1 | Dashboard | all | EXISTING | Stats from `/api/stats`. |
| 2 | Live Monitoring | all | EXISTING + NEEDS RUNTIME CHECK | Needs `best.pt` and a reachable RTSP camera. |
| 3 | Video Analysis | ADMIN, SUPER_ADMIN | EXISTING + NEEDS RUNTIME CHECK | 2 GB MP4, 8 MB chunks. No annotated-video download. |
| 4 | Camera Management | ADMIN, SUPER_ADMIN | EXISTING | 5 cameras CAM-01..05; RTSP never returned. |
| 5 | Machine Connection | ADMIN, SUPER_ADMIN | PARTIAL | Registry, logs, telemetry store. **No real OPC UA / Modbus / MQTT adapter** - needs your PLC specs. Status stays NOT_CONFIGURED/DISCONNECTED, never faked. |
| 6 | Zone & Tank Setup | all view, ADMIN+ edit | EXISTING | Global LIVE configures Z1-Z7 on assigned cameras; legacy video analysis retains its separate Z1-Z4 engine. |
| 7 | Batch Management | all | EXISTING | Basket ID vs Batch ID model preserved. |
| 8 | Process Monitoring | all | EXISTING | |
| 9 | Alerts & Anomalies | all | EXISTING | Anomaly list. Acknowledge/resolve workflow is not built. |
| 10 | Review & Approval | all | EXISTING | |
| 11 | Digital Log Sheet | all | EXISTING | Print + Excel. |
| 12 | Reports & Analytics | all | **DONE** | Daily/weekly/monthly, shift filter, tank dwell, anomalies, CSV + PDF. |
| 13 | Shift Management | view all, ADMIN+ edit | **DONE** | No seeded timings; overlap + midnight handling; handover notes. |
| 14 | Admin Management | SUPER_ADMIN | EXISTING | |
| 15 | Admin Log | SUPER_ADMIN | EXISTING | |
| 16 | Password Recovery Requests | ADMIN, SUPER_ADMIN | EXISTING | Ownership rules unchanged. |
| 17 | System Settings | SUPER_ADMIN | **DONE** | Only settings the code really uses; server-side validation; audited. |
| 18 | Audit Logs | SUPER_ADMIN | **DONE** | Search/filter/paginate/CSV; DB triggers block UPDATE/DELETE. |
| 19 | Data Backup & Recovery | SUPER_ADMIN | **DONE** (SQLite) | Online backup, SHA-256 + integrity check, retention, typed-confirmation restore, automatic rollback point. |
| 20 | Notification Center | all | **DONE** | From real anomalies / review items / backup events; per-user read state + preferences. |
| 21 | User Manual | all | EXISTING | Screenshots must be added by you. |
| 22 | Help & Support | all | **DONE** | Articles, FAQ, tickets with role-scoped visibility. |
| 23 | Live Connection | all | **DONE** | Real backend/DB/WebSocket/model/camera-config/machine status; no fake ONLINE. |
| 24 | Profile | all | **DONE** | Info, session, activity, password change. |
| 25 | Logout | all | **DONE** | Server-side token revocation + audit + cookie clear. |

Also present (not in the numbered list): User Management and User Log (ADMIN).

## Known gaps (honest list)
1. Real PLC/machine adapters (needs hardware specification).
2. Alert acknowledge/resolve workflow and camera-failure/machine-failure alert generation.
3. Camera connection *history* (only live test result and configuration are available).
4. Alembic-style migrations: the project still uses `create_all` + a small forward-only migrator.
5. PostgreSQL: supported by the ORM but not tested; in-app backup/restore is SQLite-only.
6. Frontend component/E2E browser tests are not included (backend API tests + production build are).
7. `frontend/public/roots-company-logo-sidebar.png` was not in the bundle - copy your logo there.
