# Batch Stock Save Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Stock edits on the drinks page stay local until "ยืนยันจำนวน", then go to the DB in one request as deltas.

**Architecture:** `drinks.adjust_stock(conn, changes, by)` applies deltas in one transaction; `PUT /api/admin/drinks/stock` wraps it. `admin.js` keeps a `pendingStock` map (id → original stock) instead of save timers, and a sticky bar in `index.html` confirms or cancels.

**Spec:** `docs/superpowers/specs/2026-12-15-batch-stock-design.md`

## Review Focus

1. Sale between edit and confirm → sale kept (`test_adjust_stock_keeps_concurrent_sale`).
2. One bad id in the batch → nothing saved (`test_adjust_stock_is_all_or_nothing`).
3. Delta pushing below 0 / above 999 → clamped (`test_adjust_stock_clamps`).
4. Bad body shapes (`delta: "5"`, `true`, duplicate ids, empty list) → 400 (`test_adjust_stock_rejects_bad_input`).
5. Not logged in → 401 (`test_stock_api_requires_login`).

### Task 1: Backend

**Files:** Modify `backend/drinks.py`, `backend/api_admin.py`; Test `tests/test_drinks_settings.py`, `tests/test_api.py`.

**Produces:** `adjust_stock(conn, changes, by: str) -> list[dict]`; route `PUT /api/admin/drinks/stock` (register before `/drinks/<int:id>`; body `{changes}`) → 200 list.

- [ ] Tests above + `test_adjust_stock_logs_event` + API happy path → FAIL → implement → PASS → commit.

### Task 2: Frontend

**Files:** Modify `frontend/admin/admin.js`, `frontend/admin/index.html` (bar `#stockBar` with `#stockBarText`, `#stockCancel`, `#stockConfirm`), `frontend/admin/admin.css`, `frontend/API.md`.

- Remove `STOCK_SAVE_DELAY`/`stockTimers`; `pendingStock = new Map()` (id → original stock). `changeStock(id, value)` clamps, updates `d.stock`, sets/clears pending (clear when back to original), renders.
- Row: class `is-changed` + note `เดิม X → +N` when pending.
- Confirm: `apiAdjustStock(changes)` (mock: apply deltas to MockStore drinks) → replace drinks from response, clear pending, toast `บันทึกสต็อก N รายการแล้ว`. Error: keep pending, toast `บันทึกสต็อกไม่สำเร็จ กรุณาลองใหม่`.
- Cancel: restore originals. `beforeunload` when pending. Edit dialog save clears that id from pending. Mock storage reload skipped while pending.
- [ ] Verify in browser: change 2 drinks → only 1 PUT in network log; cancel restores; reload warns. → commit.
