# API Reference (generated from the live FastAPI OpenAPI schema)

Interactive docs: `/docs` (Swagger) when the server runs. All routes except `/api/health`, `POST /api/auth/login`, `POST /api/auth/logout` and `POST /api/auth/recovery/requests` need a session cookie. Role rules are enforced server-side (see SECURITY.md).

| Method | Path | Module |
|---|---|---|
| GET | `/api/admins/` | admin-management |
| POST | `/api/admins/` | admin-management |
| PATCH | `/api/admins/{admin_id}` | admin-management |
| POST | `/api/admins/{admin_id}/reset-password` | admin-management |
| GET | `/api/anomalies` | batches |
| GET | `/api/audit` | audit |
| GET | `/api/audit/export.csv` | audit |
| GET | `/api/audit/facets` | audit |
| POST | `/api/auth/login` | authentication |
| POST | `/api/auth/logout` | authentication |
| GET | `/api/auth/me` | authentication |
| GET | `/api/auth/recovery/requests` | password-recovery |
| POST | `/api/auth/recovery/requests` | password-recovery |
| PATCH | `/api/auth/recovery/requests/{request_id}` | password-recovery |
| GET | `/api/backup` | backup |
| POST | `/api/backup` | backup |
| GET | `/api/backup/{name}/download` | backup |
| POST | `/api/backup/{name}/restore` | backup |
| GET | `/api/backup/{name}/verify` | backup |
| GET | `/api/baskets/{basket_id}` | batches |
| GET | `/api/batches` | batches |
| GET | `/api/batches/{basket_id}` | batches |
| GET | `/api/cameras` | cameras |
| PUT | `/api/cameras/{cid}` | cameras |
| GET | `/api/cameras/{cid}/live-status` | cameras |
| GET | `/api/cameras/{cid}/snapshot` | cameras |
| GET | `/api/cameras/{cid}/stream` | cameras |
| POST | `/api/cameras/{cid}/test` | cameras |
| GET | `/api/cameras/{cid}/zones` | cameras |
| PUT | `/api/cameras/{cid}/zones` | cameras |
| GET | `/api/connection` | connection |
| GET | `/api/digital-log` | digital-log |
| POST | `/api/digital-log` | digital-log |
| GET | `/api/digital-log/suggest` | digital-log |
| GET | `/api/digital-log/{sid}` | digital-log |
| PUT | `/api/digital-log/{sid}` | digital-log |
| DELETE | `/api/digital-log/{sid}` | digital-log |
| GET | `/api/digital-log/{sid}/excel` | digital-log |
| POST | `/api/digital-log/{sid}/sign` | digital-log |
| DELETE | `/api/digital-log/{sid}/sign/{role}` | digital-log |
| GET | `/api/export/excel` | batches |
| GET | `/api/health` |  |
| GET | `/api/help/articles` | help |
| POST | `/api/help/tickets` | help |
| GET | `/api/help/tickets` | help |
| PATCH | `/api/help/tickets/{tid}` | help |
| GET | `/api/logs/admins` | activity-logs |
| GET | `/api/logs/users` | activity-logs |
| GET | `/api/machines` | machines |
| GET | `/api/machines/dashboard/summary` | machines |
| PUT | `/api/machines/{machine_id}` | machines |
| GET | `/api/machines/{machine_id}/logs` | machines |
| GET | `/api/machines/{machine_id}/telemetry` | machines |
| POST | `/api/machines/{machine_id}/telemetry` | machines |
| POST | `/api/machines/{machine_id}/test` | machines |
| GET | `/api/notifications` | notifications |
| GET | `/api/notifications/preferences` | notifications |
| PUT | `/api/notifications/preferences` | notifications |
| POST | `/api/notifications/read-all` | notifications |
| GET | `/api/notifications/unread-count` | notifications |
| POST | `/api/notifications/{nid}/read` | notifications |
| GET | `/api/profile` | profile |
| PUT | `/api/profile` | profile |
| POST | `/api/profile/change-password` | profile |
| GET | `/api/report` | batches |
| GET | `/api/reports/export.csv` | reports |
| GET | `/api/reports/export.pdf` | reports |
| GET | `/api/reports/summary` | reports |
| GET | `/api/sessions` | sessions |
| POST | `/api/sessions` | sessions |
| GET | `/api/sessions/defaults` | sessions |
| GET | `/api/sessions/{sid}` | sessions |
| GET | `/api/sessions/{sid}/frame.jpg` | sessions |
| GET | `/api/sessions/{sid}/output` | sessions |
| POST | `/api/sessions/{sid}/pause` | sessions |
| POST | `/api/sessions/{sid}/resume` | sessions |
| POST | `/api/sessions/{sid}/stop` | sessions |
| GET | `/api/sessions/{sid}/stream` | sessions |
| GET | `/api/settings` | settings |
| PUT | `/api/settings` | settings |
| GET | `/api/shifts` | shifts |
| POST | `/api/shifts` | shifts |
| GET | `/api/shifts/handovers` | shifts |
| POST | `/api/shifts/handovers` | shifts |
| GET | `/api/shifts/summary` | shifts |
| PUT | `/api/shifts/{shift_id}` | shifts |
| GET | `/api/stats` | batches |
| GET | `/api/uploads` | uploads |
| POST | `/api/uploads/init` | uploads |
| GET | `/api/uploads/limits` | uploads |
| DELETE | `/api/uploads/{uid}` | uploads |
| PUT | `/api/uploads/{uid}/chunk` | uploads |
| POST | `/api/uploads/{uid}/complete` | uploads |
| GET | `/api/uploads/{uid}/snapshot` | uploads |
| GET | `/api/uploads/{uid}/status` | uploads |
| GET | `/api/uploads/{uid}/video` | uploads |
| GET | `/api/users/` | user-management |
| POST | `/api/users/` | user-management |
| PATCH | `/api/users/{user_id}` | user-management |
| POST | `/api/users/{user_id}/reset-password` | user-management |
| GET | `/{path}` |  |

## Camera previews

`GET /api/cameras/{cid}/stream` returns a per-camera `multipart/x-mixed-replace` MJPEG stream.
`GET /api/cameras/{cid}/live-status` reports the latest capture state; `ONLINE` means a frame
has been received, while `CONFIGURED` means no capture session has delivered a frame yet.
Transient capture failures report `RECONNECTING`; invalid camera configuration reports `ERROR`.
Camera source resolution tries ONVIF first and falls back only to a valid RTSP URL already saved
for that camera. It never synthesizes a stream path. ONVIF errors identify the failed stage and
safe failure category without returning credentials or the full RTSP URI.
