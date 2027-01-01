# RCPL Technical Audit

## Findings & Severity

| ID | Severity | Area | Finding | Status |
|---|---|---|---|---|
| TA-01 | High | Auth / Security | `auth.py` did not enforce `is_locked`, `account_expires_at`, `activate_at`, or persist `failed_login_attempts`. | **Fixed** |
| TA-02 | High | Access Control | No `SUPER_ADMIN` management API existed, and no last-active Super Admin protection existed. | **Fixed** (`super_admins.py`) |
| TA-03 | High | Session Revocation | Password resets did not invalidate previously issued JWT cookies. | **Fixed** (`iat < last_password_reset_at` check in `get_current_user`) |
| TA-04 | Medium | Recovery | `SUPER_ADMIN` could not view/review `USER` password recovery requests. | **Fixed** (`recovery.py`) |
| TA-05 | Medium | Admin API | `admins.py` lacked metadata fields, unlock, and force-logout endpoints. | **Fixed** |
| TA-06 | Medium | UI / IA | Administration features were scattered across 5 separate sidebar entries. | **Fixed** (consolidated into one **Administration & Security** entry with 7 tabs; legacy routes kept) |
| TA-07 | Medium | Session Revocation | `force-logout` clears `last_activity_at` and logs an audit event, but does not revoke every active JWT immediately without a `token_version` DB column. | **Partial / Documented** |
| TA-08 | Low | Testing | Automated tests and Vite build could not be executed in this environment because PowerShell is blocked by Group Policy and no `cmd.exe` tool is exposed. | **Pending User CMD Run** |

## Non-Modified Modules (Regression-Safe)
- Live Camera streaming (`camera_stream.py`), YOLO detection (`detector.py`), ByteTrack tracking, Global LIVE coordinator, 5-Camera Video Analysis (`video_analysis_5cam*.py`), Water Management, PLC/Machines, and production SQLite database (`RCPL_FULL.db`) were **not modified**.
