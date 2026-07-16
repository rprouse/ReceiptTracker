# Build Alignment: Python 3.14 / Node 22 + Reproducible Installs — Design

**Date:** 2026-07-15
**Status:** Approved (design)

## Goal

Align the container and CI runtimes with the developer's local environment
(Python 3.14 everywhere) and make the frontend install reproducible:

1. Frontend Docker build uses `npm ci` (lockfile-exact) instead of `npm install`.
2. Backend runtime image moves from `python:3.12-slim` to `python:3.14-slim`.
3. Frontend build image moves from `node:20-slim` to `node:22-slim` (current LTS).
4. CI test matrix moves in lockstep: Python 3.14, Node 22.
5. `requires-python` floor rises to `>=3.14`.
6. Documentation version references are updated so they don't drift.

## Motivation — dev/prod/CI parity

The developer runs Python 3.14 on all local machines, while the container and
CI ran 3.12. That mismatch already produced one subtle defect: the pydantic
`date`-field annotation crash (`models.py`) manifests only under 3.14, so it
was invisible in the 3.12 container/CI and only surfaced locally. Matching all
three environments on 3.14 eliminates that entire class of
"works-locally-breaks-in-container" (and the inverse) surprise.

`npm install` can silently resolve versions that drift from the committed
`package-lock.json`; `npm ci` installs exactly the lockfile and fails if
`package.json` and the lock disagree — the correct choice for a reproducible
image build. CI already uses `npm ci`; this aligns the image with CI.

## Feasibility (verified, not assumed)

`python:3.14-slim` ships no compiler, so every dependency must have a prebuilt
`cp314` wheel or the build fails. Checked PyPI directly for the binary-wheel
dependencies that typically lag a new Python release — all publish `cp314`
manylinux x86_64 wheels at their latest versions:

| Package | Latest | cp314 Linux wheel |
|---|---|---|
| pillow | 12.3.0 | yes |
| pillow-heif | 1.4.0 | yes |
| uvloop | 0.22.1 | yes |
| httptools | 0.8.0 | yes |
| watchfiles | 1.2.0 | yes |
| pydantic-core | 2.47.0 | yes |

The project venv is already Python 3.14 (local `pytest` runs on 3.14.6 and
passes), so the backend suite already exercises the target runtime.

## Changes

### 1. `Dockerfile`

Frontend stage:
- `FROM node:20-slim AS frontend` → `FROM node:22-slim AS frontend`
- `COPY frontend/package.json frontend/package-lock.json* ./`
  → `COPY frontend/package.json frontend/package-lock.json ./`
  (drop the `*` glob — `npm ci` requires the lockfile to be present)
- `RUN npm install` → `RUN npm ci`

Backend stage:
- `FROM python:3.12-slim` → `FROM python:3.14-slim`

Unchanged: the `COPY pyproject.toml` → `pip install --no-cache-dir .` →
`COPY app` ordering is a deliberate layer-caching optimization and behaves
identically on 3.14; it is out of scope.

### 2. `backend/pyproject.toml`

- `requires-python = ">=3.12"` → `requires-python = ">=3.14"`

Dependency version floors are unchanged (they are permissive `>=` floors; pip
resolves the cp314-capable latest versions today regardless of Python, so the
container is already on those versions).

### 3. `.github/workflows/tests.yml`

- backend job `setup-python`: `python-version: "3.12"` → `"3.14"`
- frontend job `setup-node`: `node-version: "20"` → `"22"`

`ci.yml` and `publish.yml` need no change: `ci.yml`'s `docker-build` and
`publish.yml`'s `build-push` build the Dockerfile, so they pick up the new base
images automatically; both call the same `tests.yml`.

### 4. Documentation

- `CLAUDE.md` tzdata gotcha: replace `python:3.12-slim` with `python:3.14-slim`.
  The note remains true — slim images still ship no OS tzdata, so `tzdata`
  stays a required backend dependency.
- `CLAUDE.md` Python-3.14 `date`-field gotcha: reframe from "this machine's
  Python 3.14" to all environments now that the container matches. No code
  change — the existing `models.py` workaround (`import datetime`, annotate as
  `datetime.date`) already covers it.
- `README.md`: **no change needed** — verified it carries no runtime version
  references (only generic `python`/`npm` command lines, no `3.12`/`node:20`).
  These are the only two version references in the docs (`CLAUDE.md:63-64`).

## Out of scope

- No dependency-floor bumps beyond `requires-python` (YAGNI).
- No change to the Dockerfile's install-layer ordering.
- No multi-arch or other CI changes — the CI/CD pipeline shipped separately.

## Error handling & edge cases

- **Missing cp314 wheel at build time:** would surface as a `pip install`
  failure in the `docker-build` CI job / local `docker compose build` before
  merge, never silently. Verified above that none are missing.
- **`npm ci` lockfile drift:** if `package.json` and `package-lock.json` ever
  disagree, `npm ci` fails the build loudly (the intended behavior). The
  lockfile is currently in sync.
- **Node 22 frontend-build regression:** caught by `docker compose build` and
  the CI frontend job (`npm run build` + `npm test`) before merge.

## Testing / verification

1. `docker compose build` end-to-end — proves `python:3.14-slim` + `pip install`
   (cp314 wheels), `node:22-slim`, and `npm ci` all resolve and the image builds.
2. Run the container and confirm `GET /health` responds (image boots on 3.14).
3. Backend `pytest` on local 3.14 (already green) and frontend `npm run build`
   + `npm test`.
4. Ship via the existing PR → CI (tests on 3.14 + node 22, `docker-build` on the
   new Dockerfile) → merge → `publish` pipeline. This is also the first
   source-change exercise of that pipeline.

## Files touched

- `Dockerfile`
- `backend/pyproject.toml`
- `.github/workflows/tests.yml`
- `CLAUDE.md` (lines 63–64: the Python-3.14 and tzdata gotchas)
- `README.md` — not modified (verified no version references)
