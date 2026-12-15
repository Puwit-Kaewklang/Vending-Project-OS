# Admin Login + Manual Door Unlock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Require login for every back-office page and API, and let a logged-in owner unlock the door from the sidebar.

**Architecture:** New `backend/auth.py` (accounts, password hashing, login throttle, `login_required` guard, secret key). `api_admin.py` gains login/logout/me/door routes and a `before_request` guard. Static serving redirects unauthenticated `/admin/*.html` to the login page. Frontend: `admin/login.html` + `login.js`; `common.js` injects user name, unlock and logout into every sidebar.

**Tech Stack:** Flask session cookie, `werkzeug.security`, existing `DoorLock`.

**Spec:** `docs/superpowers/specs/2026-12-15-admin-login-design.md`

## Global Constraints

- Kiosk endpoints (`/api/settings`, `/api/drinks`, `/api/orders...`) and `/` stay public.
- Session: permanent, 7 days, `HttpOnly`, `SameSite=Lax`. Secret: `CHILLSIP_SECRET_KEY` else file `<DB_PATH>.secret` (created once, 32 random bytes hex).
- Throttle: 5 failures per client IP → 429 for 300 s. Password ≥ 8 chars.
- Thai UI copy; commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Session for an account whose password was reset → rejected (Task 2 `test_password_change_invalidates_session`).
2. `/admin/orders.html` fetched without login → 302 to login with `next` (Task 2 `test_admin_page_redirects`); `/admin/admin.css` still 200.
3. `next` pointing off-site (`//evil.com`, `https://evil`) → ignored (Task 4 login.js only accepts paths starting with `/admin/`; backend test `test_login_page_public`).
4. Throttle counts per IP and resets after success (Task 2 `test_login_throttled_after_5_failures`).
5. Unlock when not logged in → 401, door stays locked (Task 3 `test_unlock_requires_login`).

---

### Task 1: Accounts + CLI

**Files:** Create `backend/auth.py`, `tests/test_auth.py`; Modify `backend/schema.sql` (`admins(id, username UNIQUE COLLATE NOCASE, password_hash, created_at)`), `backend/__main__.py` (argparse: no args → serve; `create-admin <username>` → getpass twice → `set_password`).

**Produces:** `set_password(conn, username: str, password: str) -> None` (create or update; username `^[A-Za-z0-9._-]{3,32}$`, password ≥ 8 else `ValueError`); `check_password(conn, username, password) -> dict | None` (`{"id","username","pw_tag"}`; `pw_tag` = last 16 chars of hash); `load_secret_key(config) -> str`.

- [ ] Tests: `test_set_and_check_password`, `test_wrong_password_none`, `test_username_case_insensitive`, `test_short_password_rejected`, `test_bad_username_rejected`, `test_reset_password_changes_tag`, `test_secret_key_persisted` (two calls same value; env override wins). → FAIL → implement → PASS → commit.

### Task 2: Login, logout, guard

**Files:** Modify `backend/auth.py`, `backend/api_admin.py`, `backend/__init__.py` (secret key, session config, admin page guard), `tests/conftest.py` (`client` logs in as `owner`/`password123`; new fixture `anon`), Create `tests/test_login.py`.

**Produces:** `current_admin() -> dict | None` (validates session `admin_id` + `pw_tag` against DB); routes `POST /api/admin/login`, `POST /api/admin/logout` (204), `GET /api/admin/me`; `before_request` on admin blueprint → 401 except login.

- [ ] Tests: `test_admin_api_requires_login` (anon GET `/api/admin/drinks` 401), `test_kiosk_api_public`, `test_login_success_and_me`, `test_login_wrong_password_401`, `test_login_bad_body_400`, `test_login_throttled_after_5_failures` (6th → 429, other IP fine), `test_logout`, `test_password_change_invalidates_session`, `test_admin_page_redirects` (`/admin/` and `/admin/orders.html` → 302 `/admin/login.html?next=...`), `test_login_page_public`, `test_admin_assets_public`. → FAIL → implement → PASS (whole suite) → commit.

### Task 3: Door unlock API

**Files:** Modify `backend/api_admin.py`; Create `tests/test_door_api.py`.

- [ ] Tests: `test_unlock_requires_login`, `test_unlock_opens_door_and_logs_user` (event `manual_unlock` detail contains `owner`), `test_unlock_failure_returns_503` (lock raises → 503 + `unlock_failed` event). → FAIL → implement → PASS → commit.

### Task 4: Frontend

**Files:** Create `frontend/admin/login.html`, `frontend/admin/login.js`; Modify `frontend/admin/common.js` (401 → `location.href = "login.html?next=" + encodeURIComponent(location.pathname + location.search)`; inject sidebar block: user name, "ปลดล็อกประตู" with `confirmAction("ปลดล็อกประตูตู้?", "ประตูจะล็อกเองเมื่อปิด หรือครบเวลาที่ตั้งไว้", "ปลดล็อก")`, "ออกจากระบบ"), `frontend/admin/admin.css` (login card + sidebar user block), `frontend/admin/settings.html` (PromptPay help text), `frontend/API.md`, `backend/README.md`.

login.js: submit → POST login; 200 → go to `next` if it starts with `/admin/` and not `//`, else `./`; 401 → "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"; 429 → "ลองผิดหลายครั้ง กรุณารอ 5 นาที".

- [ ] Verify in browser: anon → login page; wrong password message; login → drinks page with name + buttons; unlock → toast + server log unlock; logout → login page. → commit.
