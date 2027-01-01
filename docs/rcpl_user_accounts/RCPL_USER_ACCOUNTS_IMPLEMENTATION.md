# RCPL User Accounts Implementation

- **Module Path:** `frontend/src/pages/Users.jsx` (embedded inside `AdministrationSecurity.jsx` **User Accounts** tab and routed at `/users`).
- **Backend API:** `backend/app/api/users.py`
- **Database:** Reuses existing `users` and `audit_logs` tables — **zero destructive changes, zero new tables**.

## 5 Integrated Tabs
1. **Overview & Accounts:** 5 KPI cards (`Total Users`, `Active Users`, `Inactive Users`, `Locked Users`, `Expired Accounts`), backend-paginated/filtered/sorted table with 11 columns + actions, bulk actions, and row-click **User Profile Details Drawer** (4 areas: Profile Information, Account Information, Security Information, Account Change History).
2. **Create User:** 3-section form (Personal Information, Login Credentials, Account Configuration) with field-level validation, debounced username check, password strength meter, visibility toggle, generator, copy button, scheduled activation, optional expiry, and backend-enforced `role="USER"`.
3. **Security Centre:** Locked/Reset-Required/Expiring(30d)/Expired counts, **real Security Notifications** from `AuditLog` with persistent **Acknowledge** action (`SECURITY_NOTIFICATION_ACK`), plus Expiring & Expired management lists.
4. **Activity Log:** Real `AuditLog` entries including `LOGIN`, `LOGIN_FAILED`, `LOGOUT`, `ACCOUNT_AUTO_LOCKED`, `LOGIN_EXPIRED_BLOCKED`, and account changes; columns include Event ID, User/Target, Activity, Date & Time, IP Address (only when recorded by backend), Actor, Status, Details; search, user filter, activity filter, date range, pagination, and Event Detail drawer.
5. **Reports & Exports:** All 8 report cards (Complete User List, Active, Inactive, Locked, Department-wise, Account Creation, Account Expiry, User Activity) with search, department, status, and date filters for both CSV and XLSX exports.
