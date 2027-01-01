# RCPL User Accounts Security Report

- **RBAC Enforcement:** Every `/api/users/*` endpoint requires `ADMIN` or `SUPER_ADMIN`. `ADMIN` is scoped to `User.created_by_user_id == actor.id` and `User.role == "USER"`.
- **Privilege Escalation Prevention:** `POST /api/users/` hardcodes `role="USER"` and ignores any client-supplied role field.
- **No Sensitive Data Exposure:** Password hashes, JWTs, and `.env` secrets are never returned by APIs or included in CSV/XLSX exports.
- **Append-only Audit Integrity:** Acknowledgements (`SECURITY_NOTIFICATION_ACK`) append a new `AuditLog` record without modifying protected historical rows.
- **Lifecycle Enforcement:** Inactive, locked, pending-activation, and expired accounts are blocked at login and session verification (`auth.py`).
- **Remaining Item:** Multi-device immediate `force-logout` revocation requires an additive `token_version` column on `users` embedded in JWTs.
