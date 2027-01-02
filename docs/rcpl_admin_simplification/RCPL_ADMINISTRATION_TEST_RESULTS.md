# RCPL Administration Test Results

> **Environment Constraint:** Windows PowerShell 5.1 is blocked by Local Group Policy and no `cmd.exe` or browser automation tool is exposed in this environment. **Zero runtime test results have been fabricated.**

## Completed Static Checks
- `Overview` `Not found` root cause identified (`reload=False` Uvicorn has not loaded `super_admins.router` yet).
- Full role-wise `overview` payload (`users`, `admins`, `super_admins`, `security`, `counts`) matches `AdministrationSecurity.jsx`.
- Multi-device `force-logout` JWT revocation added in `auth.py` using existing `audit_logs` (`*_FORCE_LOGOUT`) with zero DB migrations.
- Complete 40-report CSV/XLSX export engine added in `super_admins.py` and wired into `AdministrationSecurity.jsx`.
- Common 11-column table pattern implemented for `ADMIN` and `SUPER_ADMIN` matching `USER`.
- Production DB (`RCPL_FULL.db`), CCTV, YOLO, ByteTrack, basket/batch tracking, and Water Management untouched.

## Pending Runtime Checks (Run in `cmd.exe`)
```cmd
cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\backend
.venv\Scripts\python.exe -m py_compile app\api\auth.py app\api\admins.py app\api\super_admins.py app\api\recovery.py app\api\users.py app\main.py

cd /d C:\Users\pc\Documents\RCPL-ROOTS\Roots_Impregnation\frontend
npm run build
```
Then restart Uvicorn (when approved) and verify `/administration` Overview, all 3 role tables, Security & Recovery, reports/exports, force-logout revocation, and RBAC in the browser.
