# RCPL Activity Security Report

- **No Sensitive Data Logged:** Regex sanitizer strips `pass`, `pwd`, `secret`, `token`, `hash`, `cookie`, `auth`, `credential`, `key` keys before DB insert.
- **No Raw JWT Exposure:** `session_ref` is a truncated SHA-256 hash (`12` hex chars) of `jti`.
- **Append-only Protection:** SQLite triggers block `UPDATE`/`DELETE` on `audit_logs`.
- **Backend RBAC:** Every `/api/activity/*` endpoint enforces role ownership server-side.
- **Multi-Device Force Logout:** `auth.py` rejects JWTs issued prior to the latest `*_FORCE_LOGOUT` event or `last_password_reset_at`.
- **Zero Impact on CCTV / YOLO / ByteTrack:** No logging added inside frame-processing loops; frontend tracking is fire-and-forget.
