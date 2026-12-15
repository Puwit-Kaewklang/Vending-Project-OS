# Drink Images Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Owner can add, replace and remove a drink's photo from the add/edit dialog.

**Architecture:** `backend/images.py` decodes/validates the JPEG data URL and writes/deletes files; `drinks.create_drink/update_drink` take an `images_dir` and handle the `image` key; `/images/<name>` serves the folder. The dialog in `admin.js` shrinks the file with canvas and sends `image`.

**Spec:** `docs/superpowers/specs/2026-12-15-drink-images-design.md`

## Review Focus

1. Non-JPEG bytes behind a jpeg prefix → 400 (`test_image_rejects_non_jpeg`).
2. Oversize (> 1 MB decoded) → 400 (`test_image_rejects_too_big`).
3. Replace / remove deletes the old file (`test_replace_image_deletes_old_file`, `test_remove_image`).
4. Path traversal on `/images/..` → not served (`test_images_route_no_traversal`).
5. Failed update (bad price + new image) writes no file (`test_bad_update_writes_no_file`).

### Task 1: Backend — `images.py`, drinks, route, config `IMAGES_DIR`; tests in `tests/test_images.py`. Commit.
### Task 2: Frontend — dialog preview/choose/remove, shrink to JPEG, send `image`; mock mode stores data URL; API.md. Browser check. Commit.
