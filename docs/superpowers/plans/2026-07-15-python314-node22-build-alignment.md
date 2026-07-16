# Python 3.14 / Node 22 Build Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align the container and CI runtimes with the developer's local Python 3.14, bump the Node build image to 22 LTS, and make the frontend image install reproducible with `npm ci`.

**Architecture:** Pure build/config/doc change across four files. No application code changes. Ships via the existing PR → CI (tests on 3.14 + Node 22, plus `docker-build`) → merge → `publish` pipeline.

**Tech Stack:** Docker (multi-stage), GitHub Actions, Python 3.14, Node 22, pytest, vitest.

## Global Constraints

Copied verbatim from `docs/superpowers/specs/2026-07-15-python314-node22-build-alignment-design.md`. Every task implicitly includes these.

- Backend runtime image: `python:3.14-slim` (was `python:3.12-slim`).
- Frontend build image: `node:22-slim` (was `node:20-slim`).
- Frontend install in the image: `npm ci` (was `npm install`); the lockfile `COPY` must be mandatory (drop the `*` glob).
- `requires-python = ">=3.14"` in `backend/pyproject.toml` (was `>=3.12`).
- CI `tests.yml`: backend `python-version: "3.14"`, frontend `node-version: "22"`.
- Dependency version floors are otherwise UNCHANGED (only `requires-python` rises). No dependency refresh. (YAGNI)
- The Dockerfile's `COPY pyproject.toml` → `pip install .` → `COPY app` layer ordering is UNCHANGED.
- Docs: `CLAUDE.md` only (lines 63–64). `README.md` is NOT modified (verified no version references).
- Local dev machine is Windows with Docker Desktop; the project venv at `backend/.venv` is already Python 3.14. Run its interpreter directly.
- YAML pre-flight for workflow edits (no actionlint installed): `backend/.venv/Scripts/python.exe -c "import yaml; yaml.safe_load(open(<file>))"`.

---

## Task 1: Dockerfile — Node 22, npm ci, Python 3.14

The load-bearing task: proves the image builds on the new runtimes with prebuilt cp314 wheels and a lockfile-exact frontend install, and that the container boots.

**Files:**
- Modify: `Dockerfile`

**Interfaces:**
- Consumes: nothing.
- Produces: an image `receipt-tracker:latest` running Python 3.14 that serves `/health`.

- [ ] **Step 1: Edit the frontend stage (Node 22 + npm ci)**

In `Dockerfile`, change the frontend stage. Replace:

```dockerfile
# --- frontend build ---
FROM node:20-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install
COPY frontend/ ./
RUN npm run build
```

with:

```dockerfile
# --- frontend build ---
FROM node:22-slim AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
```

(Two changes beyond the version: `package-lock.json*` → `package-lock.json` because `npm ci` requires the lockfile to exist, and `npm install` → `npm ci`.)

- [ ] **Step 2: Edit the backend stage (Python 3.14)**

In `Dockerfile`, change the backend runtime base image. Replace:

```dockerfile
# --- backend runtime ---
FROM python:3.12-slim
```

with:

```dockerfile
# --- backend runtime ---
FROM python:3.14-slim
```

- [ ] **Step 3: Build the image end-to-end**

Run:
```bash
docker compose build
```
Expected: build completes with no errors. The frontend stage runs `npm ci` then `npm run build`; the backend stage runs `pip install --no-cache-dir .` and installs prebuilt cp314 wheels (no source compilation, no compiler errors). If `pip` reports "Building wheel ... failed" or "no matching distribution", stop and report — a dependency lacks a cp314 wheel (the spec verified none do at latest).

- [ ] **Step 4: Confirm the image runs Python 3.14 and boots**

Run:
```bash
docker run --rm receipt-tracker:latest python --version
```
Expected: `Python 3.14.x`

Then smoke-test the HTTP surface (no env/volumes needed — `/health` has no config dependency and settings are lazy):
```bash
docker run -d --rm -p 8000:8000 --name rt-smoke receipt-tracker:latest
sleep 3
curl -s http://localhost:8000/health
docker stop rt-smoke
```
Expected: `curl` prints `{"status":"ok"}`.

- [ ] **Step 5: Commit**

```bash
git add Dockerfile
git commit -m "build: Node 22 + npm ci frontend stage, Python 3.14 runtime"
```

---

## Task 2: pyproject requires-python + CI runtime versions

Raise the Python floor and move CI's test matrix to 3.14 / Node 22 so CI exercises the same runtimes as the container and local dev. These two files are coupled: bumping `requires-python` to `>=3.14` while CI still installed under 3.12 would make `pip install` fail on CI, so they change together.

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `.github/workflows/tests.yml`

**Interfaces:**
- Consumes: nothing.
- Produces: CI test jobs pinned to Python 3.14 / Node 22.

- [ ] **Step 1: Raise the Python floor in `backend/pyproject.toml`**

Change line 8. Replace:

```toml
requires-python = ">=3.12"
```

with:

```toml
requires-python = ">=3.14"
```

Leave every `dependencies` and `optional-dependencies` entry unchanged.

- [ ] **Step 2: Verify the local install + suite still pass on 3.14**

The project venv is already Python 3.14, so this confirms the raised floor doesn't break the editable install.

Run:
```bash
cd backend && ./.venv/Scripts/python.exe -m pip install -e ".[dev]" && ./.venv/Scripts/python.exe -m pytest -q
```
Expected: install succeeds (no `requires-python` conflict); pytest ends with `60 passed` (1 pre-existing Starlette/httpx TestClient deprecation warning is expected and unrelated).

- [ ] **Step 3: Bump the backend job's Python version in `tests.yml`**

In `.github/workflows/tests.yml`, in the `backend` job's `setup-python` step, change:

```yaml
          python-version: "3.12"
```

to:

```yaml
          python-version: "3.14"
```

- [ ] **Step 4: Bump the frontend job's Node version in `tests.yml`**

In `.github/workflows/tests.yml`, in the `frontend` job's `setup-node` step, change:

```yaml
          node-version: "20"
```

to:

```yaml
          node-version: "22"
```

- [ ] **Step 5: Validate the workflow YAML and the new versions**

Run:
```bash
cd "$(git rev-parse --show-toplevel)" && backend/.venv/Scripts/python.exe -c "import yaml; d=yaml.safe_load(open('.github/workflows/tests.yml')); b=[s for s in d['jobs']['backend']['steps'] if str(s.get('uses','')).startswith('actions/setup-python')][0]['with']['python-version']; f=[s for s in d['jobs']['frontend']['steps'] if str(s.get('uses','')).startswith('actions/setup-node')][0]['with']['node-version']; assert b=='3.14', b; assert f=='22', f; print('OK tests.yml python', b, 'node', f)"
```
Expected: `OK tests.yml python 3.14 node 22`

- [ ] **Step 6: Commit**

```bash
git add backend/pyproject.toml .github/workflows/tests.yml
git commit -m "build: require Python >=3.14; CI tests on Python 3.14 + Node 22"
```

---

## Task 3: Update CLAUDE.md runtime gotchas

The two version-specific gotchas in `CLAUDE.md` name the old runtime and frame 3.14 as dev-only. Update them so they match the now-aligned environments. Documentation-only.

**Files:**
- Modify: `CLAUDE.md` (lines 63–64)

**Interfaces:**
- Consumes: nothing.
- Produces: nothing.

- [ ] **Step 1: Reframe the Python 3.14 gotcha (line 63)**

In `CLAUDE.md`, replace this bullet:

```markdown
- **Python 3.14 + Pydantic:** a model field literally named `date` with `from datetime import date` crashes on import under this machine's Python 3.14 (annotation shadowing). Use `import datetime` and annotate as `datetime.date` (field name/JSON key stay `date`). Applied in `models.py` for both `ReceiptFields.date` and `SubmitRequest.date`.
```

with:

```markdown
- **Python 3.14 + Pydantic:** a model field literally named `date` with `from datetime import date` crashes on import under Python 3.14 (annotation shadowing). Dev, CI, and the container all run 3.14, so this affects every environment. Use `import datetime` and annotate as `datetime.date` (field name/JSON key stay `date`). Applied in `models.py` for both `ReceiptFields.date` and `SubmitRequest.date`.
```

- [ ] **Step 2: Update the tzdata gotcha's image name (line 64)**

In `CLAUDE.md`, replace this bullet:

```markdown
- **tzdata in Docker:** the runtime image `python:3.12-slim` ships no OS tzdata, so `tzdata` is a `backend/pyproject.toml` dependency — keep it. Without it, `zoneinfo.ZoneInfo(settings.tz)` (the `Entered at` timestamp / `now_iso`) raises `ZoneInfoNotFoundError` in the container (the dev box works regardless).
```

with:

```markdown
- **tzdata in Docker:** the runtime image `python:3.14-slim` ships no OS tzdata, so `tzdata` is a `backend/pyproject.toml` dependency — keep it. Without it, `zoneinfo.ZoneInfo(settings.tz)` (the `Entered at` timestamp / `now_iso`) raises `ZoneInfoNotFoundError` in the container (the dev box works regardless).
```

- [ ] **Step 3: Verify the edits**

Run:
```bash
cd "$(git rev-parse --show-toplevel)" && grep -c "python:3.14-slim" CLAUDE.md && ! grep -q "python:3.12-slim" CLAUDE.md && grep -q "affects every environment" CLAUDE.md && echo "OK: docs updated, no stale 3.12-slim"
```
Expected: prints `1` then `OK: docs updated, no stale 3.12-slim`

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs(claude-md): runtimes now all Python 3.14; tzdata note names 3.14-slim"
```

---

## After all tasks — shipping

This branch (`build-alignment-py314`) ships through the pipeline built earlier: open a PR to `main` (its `ci.yml` run is the live verification — `tests / backend` on Python 3.14, `tests / frontend` on Node 22, and `docker-build` on the new Dockerfile), then merge, which triggers `publish.yml` to build and push the 3.14 image to Docker Hub. Handled by the finishing-a-development-branch skill, not a plan task.

## Self-review notes

- **Spec coverage:** Dockerfile node:22 + npm ci + python:3.14 (Task 1) ✓; `requires-python >=3.14` (Task 2 Step 1) ✓; CI Python 3.14 + Node 22 (Task 2 Steps 3–4) ✓; CLAUDE.md 63–64 (Task 3) ✓; README not touched (Global Constraints) ✓; dependency floors unchanged (Global Constraints) ✓; layer ordering unchanged (Global Constraints) ✓.
- **Coupling note:** Task 2 keeps `requires-python` and CI Python in the same task so no committed state has the floor above the CI runtime.
- **Verification realism:** Task 1 needs Docker Desktop running (available on this box — prior stages ran `docker compose build`). The `/health` smoke test needs no env because settings are lazy (`Depends(get_settings)`) and `/health` returns a static dict.
