# RCPL Administration Reports Documentation

Endpoints:
- `GET /api/super-admins/reports/export.csv`
- `GET /api/super-admins/reports/export.xlsx`

Supported filters: `report_type`, `role`, `status`, `department`, `date_from`, `date_to`, `activity_type`, `q`.

## Report Categories
- **User Reports:** `all_users`, `active_users`, `deactivated_users`, `locked_users`, `expired_users`, `department_users`, `new_users`
- **Admin Reports (`SUPER_ADMIN` only):** `all_admins`, `active_admins`, `deactivated_admins`, `locked_admins`, `expired_admins`, `new_admins`
- **Super Admin Reports (`SUPER_ADMIN` only):** `all_super_admins`, `active_super_admins`, `deactivated_super_admins`, `locked_super_admins`, `expired_super_admins`, `new_super_admins`
- **Consolidated Reports:** `all_accounts`, `all_active`, `all_deactivated`, `all_locked`, `all_expired`, `role_summary`, `department_summary`, `creation_history`
- **Security Reports:** `failed_logins`, `account_lockouts`, `password_resets`, `account_unlocks`, `force_logouts`, `security_incidents`, `password_recovery`
- **Activity Reports:** `login_history`, `logout_history`, `account_creation_events`, `profile_modifications`, `activation_events`, `admin_actions`

**Security Guarantee:** Password hashes, JWTs, and `.env` secrets are never included in any export.
