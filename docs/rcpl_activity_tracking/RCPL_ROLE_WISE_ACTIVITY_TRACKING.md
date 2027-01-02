# RCPL Role-Wise Activity Tracking

Independent chronological tracking for **USER**, **ADMIN**, and **SUPER_ADMIN** reusing the existing append-only `audit_logs` table.

- **Client Tracking Utility:** `frontend/src/activityTracker.js` (`trackActivity()`, `usePageActivityTracking()`).
- **Deduplication:** 2-second sliding window on both frontend (`RECENT_CACHE`) and backend (`_recent_events`) to suppress React StrictMode / re-render duplicates.
- **Privacy:** Strips keys matching `(pass|pwd|secret|token|hash|cookie|auth|credential|key)`; never logs keystrokes, mouse coordinates, JWTs, or passwords.
- **Client Metadata:** Parses browser and OS from `User-Agent`, records IP from `request.client.host`, and derives a safe 12-char SHA-256 `session_ref` from `jti`.
