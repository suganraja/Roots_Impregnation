# RCPL Administration UI Changes

- **`frontend/src/pages/Users.jsx`:** Added optional `embedded = false` prop. When `embedded` is true inside `AdministrationSecurity.jsx`, hides the nested 5-tab bar and duplicate KPI strip and toggles cleanly between User List and Create User. Standalone `/users` retains all 5 tabs.
- **`frontend/src/pages/AdministrationSecurity.jsx`:**
  - Simplified from 7 tabs to **6 distinct, zero-overlap sections** (merged `Activity Logs` and `Audit & Reports` into `Activity, Audit & Reports`).
  - `Overview` displays strictly high-level metrics + `Recent Critical Security Alerts` with explicit loading and error states (no fake zeros or dashes masking errors).
  - `Security & Recovery` now centralizes Locked Accounts, Recovery Requests, Security Incidents (with Acknowledge), Expiring Accounts, and Expired Accounts.
  - `Activity, Audit & Reports` provides one chronological table + Event Detail drawer + CSV/XLSX exports.
- **Design System:** Preserved `#F97316`, `#EA580C`, `#FFFFFF`, `#F8FAFC`, `#E5E7EB`, `#171717`, `#737373`, `#FFF7ED`.
- **Unmodified Modules:** CCTV, YOLO, ByteTrack, basket tracking, batch management, Water Management, and production database were untouched.
