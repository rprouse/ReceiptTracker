# CI/CD GitHub Actions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add GitHub Actions that test every PR to `main` (and verify the image builds) and publish the Docker image to Docker Hub `rprouse/receipt-tracker` on every merge to `main`.

**Architecture:** Three workflow files under `.github/workflows/`. A reusable `tests.yml` (`workflow_call`) holds the one-and-only test definition and is called by both `ci.yml` (PR gate + no-push Docker build) and `publish.yml` (push-to-main → build & push to Docker Hub). "Reuse on main" is buildx `type=gha` layer-cache reuse, not image promotion.

**Tech Stack:** GitHub Actions, `docker/*` actions (buildx, login, metadata, build-push), Docker Hub, Python 3.12 + pytest, Node 20 + vitest.

## Global Constraints

Copied verbatim from `docs/superpowers/specs/2026-07-15-cicd-github-actions-design.md`. Every task's requirements implicitly include these.

- **Docker Hub image name:** `rprouse/receipt-tracker` (public repo).
- **Platforms:** `linux/amd64` only — no multi-arch.
- **Tags on publish:** `latest` + short-SHA (`sha-<short>`), via `docker/metadata-action`.
- **Python:** `3.12`; install `pip install -e ".[dev]"`; run pytest from `backend/`.
- **Node:** `20`; use `npm ci` (lockfile exists); run `npm run build` (strict `tsc` + vite) and `npm test` (vitest) from `frontend/`.
- **Secrets:** `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Docker Hub access token, not a password). Publish job authenticates with these; PR CI never logs in.
- **Pinned action major versions:** `actions/checkout@v4`, `actions/setup-python@v5`, `actions/setup-node@v4`, `docker/setup-buildx-action@v3`, `docker/login-action@v3`, `docker/metadata-action@v5`, `docker/build-push-action@v6`.
- **Caching:** buildx `cache-from: type=gha` + `cache-to: type=gha,mode=max` in both the PR docker-build and the publish build.
- **Local YAML pre-flight** (no actionlint on this box): validate with the venv interpreter —
  `backend/.venv/Scripts/python.exe -c "import yaml,sys; yaml.safe_load(open(sys.argv[1])); print('OK', sys.argv[1])" <file>`.

---

## Task 1: Reusable test workflow (`tests.yml`)

Holds the single source of truth for the test suites. It has no trigger of its own (`workflow_call`), so it is verified structurally here; its functional run is exercised the first time `ci.yml` (Task 2) opens a PR.

**Files:**
- Create: `.github/workflows/tests.yml`

**Interfaces:**
- Consumes: nothing.
- Produces: a reusable workflow callable as `uses: ./.github/workflows/tests.yml` with no `with:` inputs and no required secrets. Defines two jobs: `backend`, `frontend`.

- [ ] **Step 1: Write `.github/workflows/tests.yml`**

```yaml
name: tests

on:
  workflow_call:

jobs:
  backend:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: backend
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
          cache-dependency-path: backend/pyproject.toml
      - name: Install (with dev extras)
        run: pip install -e ".[dev]"
      - name: Run pytest
        run: python -m pytest -q

  frontend:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: frontend
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: "20"
          cache: npm
          cache-dependency-path: frontend/package-lock.json
      - name: Install
        run: npm ci
      - name: Build (tsc typecheck + vite)
        run: npm run build
      - name: Test (vitest)
        run: npm test
```

- [ ] **Step 2: Validate YAML is well-formed and has both jobs**

Run:
```bash
backend/.venv/Scripts/python.exe -c "import yaml; d=yaml.safe_load(open('.github/workflows/tests.yml')); assert 'workflow_call' in d[True], 'missing workflow_call trigger'; assert set(d['jobs'])=={'backend','frontend'}, d['jobs']; print('OK: tests.yml', list(d['jobs']))"
```
Expected: `OK: tests.yml ['backend', 'frontend']`
(Note: PyYAML parses the `on:` key as Python boolean `True`, hence `d[True]` — this is expected, not a bug.)

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/tests.yml
git commit -m "ci: add reusable test workflow (pytest + frontend build/vitest)"
```

---

## Task 2: PR CI workflow (`ci.yml`)

Runs the reusable tests and builds the Docker image without pushing on every PR to `main`. This is the first end-to-end verifiable deliverable — opening a PR runs it for real.

**Files:**
- Create: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: `tests.yml` from Task 1 via `uses: ./.github/workflows/tests.yml`.
- Produces: PR status checks `tests / backend`, `tests / frontend`, `docker-build`.

- [ ] **Step 1: Write `.github/workflows/ci.yml`**

```yaml
name: ci

on:
  pull_request:
    branches: [main]

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  tests:
    uses: ./.github/workflows/tests.yml

  docker-build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - name: Build image (no push)
        uses: docker/build-push-action@v6
        with:
          context: .
          push: false
          platforms: linux/amd64
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

- [ ] **Step 2: Validate YAML well-formed with expected trigger and jobs**

Run:
```bash
backend/.venv/Scripts/python.exe -c "import yaml; d=yaml.safe_load(open('.github/workflows/ci.yml')); assert d[True]['pull_request']['branches']==['main'], d[True]; assert set(d['jobs'])=={'tests','docker-build'}, d['jobs']; assert d['jobs']['tests']['uses']=='./.github/workflows/tests.yml'; print('OK: ci.yml', list(d['jobs']))"
```
Expected: `OK: ci.yml ['tests', 'docker-build']`

- [ ] **Step 3: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: add PR workflow (reusable tests + no-push docker build)"
```

- [ ] **Step 4: Functionally verify on a real PR**

Push the current branch and open a PR against `main`, then watch the checks:
```bash
git push -u origin HEAD
gh pr create --fill --base main
gh pr checks --watch
```
Expected: `tests / backend`, `tests / frontend`, and `docker-build` all report **pass**. If any fail, read logs with `gh run view --log-failed` and fix before proceeding.

---

## Task 3: Publish workflow (`publish.yml`)

On push to `main`, re-run the tests as a gate, then build and push to Docker Hub. Requires the two repo secrets to exist first.

**Files:**
- Create: `.github/workflows/publish.yml`

**Interfaces:**
- Consumes: `tests.yml` from Task 1; repo secrets `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`.
- Produces: images at `docker.io/rprouse/receipt-tracker:latest` and `:sha-<short>`.

- [ ] **Step 1: Create the Docker Hub access token and set repo secrets**

The token value comes from the user (created at hub.docker.com → Account Settings → Security → New Access Token, Read/Write scope). With that token in hand:
```bash
gh secret set DOCKERHUB_USERNAME --body "rprouse"
gh secret set DOCKERHUB_TOKEN     # paste the token when prompted (no --body, so it isn't echoed)
```
Verify both exist:
```bash
gh secret list
```
Expected: both `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` are listed.

- [ ] **Step 2: Write `.github/workflows/publish.yml`**

```yaml
name: publish

on:
  push:
    branches: [main]

permissions:
  contents: read

concurrency:
  group: publish-main
  cancel-in-progress: false

jobs:
  tests:
    uses: ./.github/workflows/tests.yml

  build-push:
    needs: tests
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - name: Log in to Docker Hub
        uses: docker/login-action@v3
        with:
          registry: docker.io
          username: ${{ secrets.DOCKERHUB_USERNAME }}
          password: ${{ secrets.DOCKERHUB_TOKEN }}
      - name: Compute tags and labels
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: rprouse/receipt-tracker
          tags: |
            type=raw,value=latest
            type=sha
      - name: Build and push
        uses: docker/build-push-action@v6
        with:
          context: .
          push: true
          platforms: linux/amd64
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

(`type=sha` emits `sha-<7-char-short-sha>` by default — its default prefix is already `sha-`.)

- [ ] **Step 3: Validate YAML well-formed with expected trigger, gate, and image name**

Run:
```bash
backend/.venv/Scripts/python.exe -c "import yaml; d=yaml.safe_load(open('.github/workflows/publish.yml')); assert d[True]['push']['branches']==['main'], d[True]; assert d['jobs']['build-push']['needs']=='tests'; steps=d['jobs']['build-push']['steps']; assert any(s.get('with',{}).get('images')=='rprouse/receipt-tracker' for s in steps), 'image name missing'; assert any(s.get('with',{}).get('push') is True for s in steps), 'push not enabled'; print('OK: publish.yml')"
```
Expected: `OK: publish.yml`

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/publish.yml
git commit -m "ci: add publish workflow (build + push to Docker Hub on main)"
```

- [ ] **Step 5: Functionally verify after merge to main**

This can only be verified once the change reaches `main` (via merging the PR from Task 2, with `publish.yml` included). After the merge:
```bash
gh run watch $(gh run list --workflow=publish.yml --limit 1 --json databaseId --jq '.[0].databaseId')
docker pull rprouse/receipt-tracker:latest
```
Expected: the `publish` run's `tests` and `build-push` jobs pass, and both `latest` and a `sha-<short>` tag appear at https://hub.docker.com/r/rprouse/receipt-tracker/tags. If `build-push` fails at the login step, re-check the Step 1 secrets.

---

## Task 4: Document CI/CD setup in README

Record the one-time secret setup and what the pipeline does, so the deploy path is reproducible.

**Files:**
- Modify: `README.md` (add a new top-level section)

**Interfaces:**
- Consumes: nothing.
- Produces: nothing (documentation only).

- [ ] **Step 1: Add a "Continuous integration & publishing" section to `README.md`**

Insert the following section (choose a sensible location — after the build/run instructions, before any deployment notes):

```markdown
## Continuous integration & publishing

Three GitHub Actions workflows live in `.github/workflows/`:

- **`tests.yml`** — reusable (`workflow_call`); runs backend `pytest` and the
  frontend `npm run build` (strict `tsc` typecheck) + `npm test` (vitest).
- **`ci.yml`** — on every pull request to `main`: runs `tests.yml` and builds
  the Docker image (without pushing) to catch Dockerfile breakage before merge.
- **`publish.yml`** — on every push to `main`: re-runs `tests.yml`, then builds
  and pushes the image to Docker Hub `rprouse/receipt-tracker` (tags `latest`
  and `sha-<short>`, `linux/amd64`). Builds reuse a buildx GitHub Actions layer
  cache, so unchanged layers are near-instant.

### One-time setup

The publish workflow needs a Docker Hub access token:

1. At hub.docker.com → **Account Settings → Security → New Access Token**,
   create a token with **Read/Write** scope.
2. Add two GitHub Actions repository secrets (Settings → Secrets and variables
   → Actions), or via the CLI:
   ```bash
   gh secret set DOCKERHUB_USERNAME --body "rprouse"
   gh secret set DOCKERHUB_TOKEN     # paste the access token when prompted
   ```

The public `rprouse/receipt-tracker` repository is created automatically on the
first push. To deploy, pull the new image on the host and recreate the
container (`docker compose pull && docker compose up -d`).
```

- [ ] **Step 2: Verify the section reads correctly**

Run:
```bash
grep -n "Continuous integration & publishing" README.md && grep -c "rprouse/receipt-tracker" README.md
```
Expected: the heading line prints, and the image name appears at least twice.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: document CI/CD workflows and Docker Hub setup"
```

---

## Self-review notes

- **Spec coverage:** `tests.yml` (Task 1) ✓, `ci.yml` PR gate + no-push docker build (Task 2) ✓, `publish.yml` push-to-main → Docker Hub with `latest`+`sha` tags, gha cache, tests-gate, amd64 (Task 3) ✓, secrets + README docs (Tasks 3–4) ✓, concurrency rules ✓, "reuse = layer cache" honored via `type=gha` in both build steps ✓.
- **No image promotion:** publish rebuilds from the merged tree; the PR image is never promoted (matches the spec's key decision).
- **Ordering caveat:** `ci.yml` (Task 2) cannot be functionally verified until it and `tests.yml` are on a PR branch; `publish.yml` (Task 3) cannot be functionally verified until it reaches `main`. Steps note this explicitly rather than pretending they run locally.
