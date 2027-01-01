# RCPL Test Results

> **Environment Constraint:** Windows PowerShell 5.1 is blocked by Local Group Policy on this host, and no `cmd.exe` or browser automation tool is exposed in this agent environment. No test result below has been fabricated.

## Execution Status
| Suite / Check | Status | Notes |
|---|---|---|
| Backend Python syntax / import check | **NOT EXECUTED** | Run via `cmd.exe` after restart approval |
| Auth / Lockout / Expiry / RBAC tests | **NOT EXECUTED** | Verify via pytest / API calls in `cmd.exe` |
| Super Admin last-active guard test | **NOT EXECUTED** | Verify `PATCH /api/super-admins/{id}` with `is_active: false` returns `409` when only 1 active |
| Frontend production build (`npm run build`) | **NOT EXECUTED** | Run in `frontend\` via `cmd.exe` |
| Browser UI verification (`/administration`, 7 tabs) | **NOT EXECUTED** | Chrome remote debugging unavailable |
| Impregnation / CCTV / Video Analysis regression | **NOT MODIFIED** | No CCTV, YOLO, ByteTrack, or DB files were altered |

## Recommended CMD Verification Commands
```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\frontend
npm run build

cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile app\api\auth.py app\api\admins.py app\api\super_admins.py app\api\recovery.py app\main.py
```
