# CI/CD with GitHub Actions — Design

**Date:** 2026-07-15
**Status:** Approved (design)

## Goal

Add GitHub Actions so that:

1. **Every pull request to `main`** automatically runs the backend and frontend
   test suites and verifies the Docker image builds — before merge.
2. **Every merge/push to `main`** builds the image and publishes it to Docker Hub
   at `docker.io/rprouse/receipt-tracker` (public repo).

Single-user personal project; the goal is a reliable gate on PRs and a
hands-off publish on main, not a heavyweight release pipeline.

## Non-goals

- No multi-arch images — `linux/amd64` only (matches the x86 deploy host).
- No semantic-version / git-tag releases — `latest` + short-SHA tags only.
- No deployment step — publishing the image to Docker Hub is the end of the
  pipeline. Pulling/redeploying on the server stays manual.
- No literal "promote the PR-built image to main" (see Key decisions).

## Toolchain (matches the repo)

- Python **3.12** (`requires-python = ">=3.12"`); dev extras `pytest`,
  `pytest-asyncio`; run from `backend/`.
- Node **20** (matches Dockerfile `node:20-slim`); `package-lock.json` exists,
  so `npm ci` is used; run from `frontend/`.
- `npm run build` is `tsc && vite build` — the strict-TypeScript typecheck gate.
- `npm test` is `vitest run`.

## Architecture — three workflow files

DRY is achieved with one reusable test workflow called by both the PR and the
publish workflows, so the test definition lives in exactly one place.

### 1. `.github/workflows/tests.yml` — reusable (`on: workflow_call`)

Two jobs, run in parallel:

- **backend**
  - `actions/checkout@v4`
  - `actions/setup-python@v5` with `python-version: "3.12"` and pip caching
  - `pip install -e ".[dev]"` (working-directory `backend`)
  - `python -m pytest -q` (working-directory `backend`)
- **frontend**
  - `actions/checkout@v4`
  - `actions/setup-node@v4` with `node-version: "20"`, `cache: npm`,
    `cache-dependency-path: frontend/package-lock.json`
  - `npm ci` (working-directory `frontend`)
  - `npm run build` (working-directory `frontend`) — strict `tsc` typecheck + build
  - `npm test` (working-directory `frontend`) — vitest

### 2. `.github/workflows/ci.yml` — PR gate

- Trigger: `on: pull_request` targeting `main`.
- `concurrency` group keyed on the PR ref with `cancel-in-progress: true`, so a
  new push supersedes an in-flight run.
- Jobs:
  - **tests**: `uses: ./.github/workflows/tests.yml`
  - **docker-build**:
    - `docker/setup-buildx-action@v3`
    - `docker/build-push-action@v6` with `push: false`,
      `cache-from: type=gha`, `cache-to: type=gha,mode=max`
    - Proves the Dockerfile builds end-to-end (frontend build + backend install)
      and seeds the layer cache the publish workflow reuses.

### 3. `.github/workflows/publish.yml` — publish on main

- Trigger: `on: push` to `main`.
- `permissions: { contents: read }` (Docker Hub auth is via secrets, so no
  `packages: write` is needed).
- `concurrency` group `publish-main` with `cancel-in-progress: false` (don't
  cancel a publish midway).
- Jobs:
  - **tests**: `uses: ./.github/workflows/tests.yml` — gates the publish even on
    a direct push to `main` (not just PR merges).
  - **build-push** (`needs: tests`):
    - `docker/setup-buildx-action@v3`
    - `docker/login-action@v3` → registry `docker.io`, `username`
      `${{ secrets.DOCKERHUB_USERNAME }}`, `password`
      `${{ secrets.DOCKERHUB_TOKEN }}`
    - `docker/metadata-action@v5` with `images: rprouse/receipt-tracker` and
      tags: `type=raw,value=latest` + `type=sha,prefix=sha-` (short SHA)
    - `docker/build-push-action@v6` with `push: true`,
      `platforms: linux/amd64`, `cache-from: type=gha`,
      `cache-to: type=gha,mode=max`, and the metadata-action `tags`/`labels`.

## Data flow

```
PR opened/updated ──> ci.yml
                        ├─ tests.yml (backend pytest + frontend build/test)
                        └─ docker-build (build, push:false, gha cache)

merge/push to main ──> publish.yml
                        ├─ tests.yml (same suites, re-run as a gate)
                        └─ build-push (build, push:true → docker.io/rprouse/receipt-tracker
                                        tags: latest, sha-<short>; reuses gha cache)
```

## Key decisions

- **"Reuse on main" = layer-cache reuse, not image promotion.** A merge/squash
  produces a new commit whose tree differs from the PR head, so the PR-built
  image no longer corresponds to what is on `main`; publishing it would ship
  untested bytes. Instead, both workflows use buildx `type=gha` cache:
  unchanged layers (npm install, pip install, frontend build) are restored
  near-instantly. GitHub cache scoping lets PRs read the base-branch cache and
  lets `main` reuse its own — which is the useful direction. This gives fast
  main builds without the correctness hazard of promoting the PR artifact.
- **Reusable `tests.yml`** over duplicating steps in both workflows: one source
  of truth for the test definition; the publish path re-runs tests so a direct
  push to `main` can never publish an untested image.
- **Docker Hub over GHCR**: user preference. Auth via a Docker Hub **access
  token** (scoped, revocable) rather than an account password.
- **amd64-only, `latest` + short-SHA tags**: matches the single x86 host and
  keeps every published image traceable to a commit without manual versioning.

## Secrets & one-time setup (documented in README)

1. Create a Docker Hub access token (hub.docker.com → Account Settings →
   Security → New Access Token, Read/Write scope).
2. Add two GitHub Actions repository secrets:
   - `DOCKERHUB_USERNAME` = `rprouse`
   - `DOCKERHUB_TOKEN` = the access token
3. The public repo `rprouse/receipt-tracker` is auto-created on first push
   (Docker Hub defaults new repos to public); no pre-creation required.

## Error handling & edge cases

- **Missing secrets**: `login-action` fails fast with a clear error; no image is
  pushed. PR CI is unaffected (it never logs in).
- **Test failure on main**: `build-push` has `needs: tests`, so a failing suite
  blocks the publish; no image is pushed.
- **Dockerfile breakage**: caught on the PR by `docker-build` (push:false)
  before merge, not first discovered on main.
- **Concurrent PR pushes**: superseded CI runs are cancelled; publish runs are
  not cancelled mid-flight.

## Testing / verification

- Open a throwaway PR and confirm both `tests` jobs and `docker-build` run and
  pass, and that a deliberately failing test blocks the PR.
- Merge to `main` and confirm the image appears at
  `docker.io/rprouse/receipt-tracker` with `latest` and `sha-<short>` tags.
- Verify a subsequent no-op change to `main` builds noticeably faster (cache
  hit) than the first.

## Files added

- `.github/workflows/tests.yml`
- `.github/workflows/ci.yml`
- `.github/workflows/publish.yml`
- README section documenting the Docker Hub secrets / one-time setup.
