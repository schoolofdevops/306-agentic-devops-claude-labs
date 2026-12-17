# Pipeline stages: the pinned commands

The reference for `SKILL.md`. Each stage is one job in `.github/workflows/ci.yml`. Versions are pinned and tested
(2026-12-17, GitHub's `ubuntu-latest` runners): trivy 0.63.0, gitleaks 8.30.1, semgrep 1.139.0, detect-secrets
1.5.0, the ZAP stable image, Python 3.13, Go 1.27.

## The top of the workflow

```yaml
name: ci

# Every push and pull request runs the whole pipeline. The full dynamic scan (several minutes) runs on pushes,
# nightly and by hand; pull requests get the one-minute baseline.
on:
  push:
  pull_request:
  schedule:
    - cron: "0 3 * * *"
  workflow_dispatch:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

env:
  TRIVY_IMAGE: aquasec/trivy:0.63.0
  GITLEAKS_IMAGE: zricethezav/gitleaks:v8.30.1
  SEMGREP_IMAGE: semgrep/semgrep:1.139.0
  DETECT_SECRETS_VERSION: "1.5.0"
  ZAP_IMAGE: ghcr.io/zaproxy/zaproxy:stable
  FULL_DAST: ${{ github.event_name != 'pull_request' }}

jobs:
```

## compose.yaml (stages 3 and 8)

```yaml
# The application for integration tests and the dynamic scan: the same file on a laptop and in the pipeline.
#   laptop:   docker compose up -d --build --wait
#   pipeline: docker compose up -d --no-build --wait   (after loading the images the build job made)
# Host ports move with ORDERS_API_PORT and INVENTORY_API_PORT if 8080 or 8081 is taken.
services:
  postgres:
    image: postgres:16-alpine
    environment: { POSTGRES_USER: orders, POSTGRES_PASSWORD: orders, POSTGRES_DB: orders }
    healthcheck: { test: ["CMD", "pg_isready", "-U", "orders"], interval: 2s, retries: 30 }
  inventory-api:
    image: northstar/inventory-api:ci
    build: inventory-api
    ports: ["127.0.0.1:${INVENTORY_API_PORT:-8081}:8081"]
  migrate:
    image: northstar/orders-api:ci
    build: orders-api
    command: ["python", "-m", "src.migrate"]
    environment: { DATABASE_URL: "postgresql+asyncpg://orders:orders@postgres:5432/orders" }
    depends_on: { postgres: { condition: service_healthy } }
  orders-api:
    image: northstar/orders-api:ci
    environment:
      DATABASE_URL: "postgresql+asyncpg://orders:orders@postgres:5432/orders"
      INVENTORY_API_URL: "http://inventory-api:8081"
    ports: ["127.0.0.1:${ORDERS_API_PORT:-8080}:8080"]
    depends_on:
      migrate: { condition: service_completed_successfully }
      inventory-api: { condition: service_started }
```

## Stage 1: Build: images are built once, in their own job, so a failing scan never stops the tests or the DAST.

```yaml
  # 1. Build: images are built once, in their own job, so a failing scan never stops the tests or the DAST.
  images:
    name: build images
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t northstar/orders-api:ci orders-api
      - run: docker build -t northstar/inventory-api:ci inventory-api
      - name: images run as non-root
        run: |
          for i in orders-api inventory-api; do
            u=$(docker image inspect northstar/$i:ci --format '{{.Config.User}}')
            echo "$i user=$u"; [ -n "$u" ] && [ "$u" != "root" ] && [ "$u" != "0" ]
          done
      - run: docker save northstar/orders-api:ci northstar/inventory-api:ci -o images.tar
      - uses: actions/upload-artifact@v4
        with: { name: images, path: images.tar, retention-days: 1 }
```

## Stage 2: Unit tests

```yaml
  # 2. Unit tests
  unit-orders:
    name: unit tests (orders-api)
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: orders-api } }
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.13", cache: pip, cache-dependency-path: orders-api/requirements.txt }
      - run: pip install -r requirements.txt pytest pytest-asyncio httpx
      - run: python -m pytest -q --ignore=tests/integration

  unit-inventory:
    name: unit tests (inventory-api)
    runs-on: ubuntu-latest
    defaults: { run: { working-directory: inventory-api } }
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-go@v5
        with: { go-version: "1.27", cache-dependency-path: inventory-api/go.sum }
      - run: go vet ./... && go test ./...
```

## Stage 3: Integration tests against the running services

```yaml
  # 3. Integration tests against the running services
  integration:
    name: integration tests
    needs: [images]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/download-artifact@v4
        with: { name: images }
      - run: docker load -i images.tar
      - run: docker compose up -d --no-build --wait
      - uses: actions/setup-python@v5
        with: { python-version: "3.13" }
      - run: pip install pytest httpx
      - run: python -m pytest -q orders-api/tests/integration
        env: { ORDERS_URL: "http://127.0.0.1:8080", INVENTORY_URL: "http://127.0.0.1:8081" }
      - if: failure()
        run: docker compose logs
```

## Stage 4: Dependency scan (SCA). Accepted findings: security/trivyignore, owned by the security reviewers.

```yaml
  # 4. Dependency scan (SCA). Accepted findings: security/trivyignore, owned by the security reviewers.
  sca:
    name: dependency scan (SCA)
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: trivy, HIGH and CRITICAL in dependencies
        run: docker run --rm -v "$PWD:/src" -w /src $TRIVY_IMAGE fs --scanners vuln --severity HIGH,CRITICAL
             --ignorefile security/trivyignore --exit-code 1 --no-progress .
```

## Stage 5: Static analysis (SAST), from the pinned container: a crash must not look like a finding.

```yaml
  # 5. Static analysis (SAST), from the pinned container: a crash must not look like a finding.
  sast:
    name: static analysis (SAST)
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: semgrep, blocking findings
        run: docker run --rm -v "$PWD:/src" -w /src $SEMGREP_IMAGE
             semgrep scan --metrics=off --config p/python --config p/golang --severity ERROR --error .
```

## Stage 6: Secret scan, two scanners: gitleaks (rules, plus a rule for Northstar's key format) and detect-secrets

```yaml
  # 6. Secret scan, two scanners: gitleaks (rules, plus a rule for Northstar's key format) and detect-secrets
  #    (entropy), because gitleaks' default rules missed `NAME: str = "..."`.
  secrets:
    name: secret scan
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }
      - name: gitleaks, the files in this commit
        run: docker run --rm -v "$PWD:/repo" $GITLEAKS_IMAGE dir --no-banner --redact --verbose
             --config /repo/security/gitleaks.toml /repo
      - uses: actions/setup-python@v5
        if: always()
        with: { python-version: "3.13" }
      - name: detect-secrets, high-entropy strings (a second opinion)
        if: always()
        run: |
          pip install -q detect-secrets==$DETECT_SECRETS_VERSION
          detect-secrets scan --disable-plugin KeywordDetector --disable-plugin BasicAuthDetector . > ds.json
          jq -r '.results | to_entries[] | .key as $f | .value[] | "\($f):\(.line_number) \(.type)"' ds.json
          jq -e '.results == {}' ds.json > /dev/null
      - name: gitleaks, the whole history (nightly and by hand)
        if: always() && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')
        run: docker run --rm -v "$PWD:/repo" $GITLEAKS_IMAGE git --no-banner --redact
             --config /repo/security/gitleaks.toml --gitleaks-ignore-path /repo/security/gitleaksignore
             --log-opts=HEAD /repo
```

## Stage 7: Image scan

```yaml
  # 7. Image scan
  image-scan:
    name: image scan
    needs: [images]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/download-artifact@v4
        with: { name: images }
      - run: docker load -i images.tar
      - name: trivy, HIGH and CRITICAL in images
        run: |
          rc=0
          for i in orders-api inventory-api; do
            docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v "$PWD:/src" -w /src $TRIVY_IMAGE \
              image --severity HIGH,CRITICAL --ignore-unfixed --ignorefile security/trivyignore --exit-code 1 \
              --no-progress northstar/$i:ci || rc=1
          done
          exit $rc
```

## Stage 8: Dynamic scan (DAST) against a running copy. security/zap-rules.tsv decides what blocks.

```yaml
  # 8. Dynamic scan (DAST) against a running copy. security/zap-rules.tsv decides what blocks.
  dast:
    name: dynamic scan (DAST)
    needs: [images]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/download-artifact@v4
        with: { name: images }
      - run: docker load -i images.tar
      - name: start the application with one order
        run: |
          docker compose up -d --no-build --wait
          curl -sf -X POST http://127.0.0.1:8080/api/v1/orders -H 'content-type: application/json' \
            -d '{"product_id":"PROD-001","quantity":1}'
      - name: ZAP baseline (passive, about a minute)
        if: env.FULL_DAST != 'true'
        run: |
          mkdir -p zap && cp security/zap-rules.tsv zap/ && chmod -R 777 zap
          docker run --rm --network host -v "$PWD/zap:/zap/wrk:rw" $ZAP_IMAGE \
            zap-baseline.py -t http://127.0.0.1:8080/ -c zap-rules.tsv -I -J baseline.json
      - name: ZAP active scans of the API and of a known page
        if: env.FULL_DAST == 'true'
        run: |
          mkdir -p zap && cp security/zap-rules.tsv zap/ && chmod -R 777 zap
          rc=0
          docker run --rm --network host -v "$PWD/zap:/zap/wrk:rw" $ZAP_IMAGE \
            zap-api-scan.py -t http://127.0.0.1:8080/openapi.json -f openapi -c zap-rules.tsv -I -J api.json \
            -z "-config scanner.maxScanDurationInMins=6" || rc=1
          docker run --rm --network host -v "$PWD/zap:/zap/wrk:rw" $ZAP_IMAGE \
            zap-full-scan.py -t "http://127.0.0.1:8080/api/v1/orders/1/receipt?note=hello" -m 1 -c zap-rules.tsv -I \
            -J pages.json -z "-config scanner.maxScanDurationInMins=4" || rc=1
          exit $rc
      - if: always()
        uses: actions/upload-artifact@v4
        with: { name: zap-reports, path: zap/*.json, if-no-files-found: ignore }
```

## Stage 9: Release gate: every stage must pass. This job is the check GitHub enforces; Claude's verdict is advisory

```yaml
  # 9. Release gate: every stage must pass. This job is the check GitHub enforces. Claude's verdict
  #    (scripts/release_verdict.py) is advisory: a person runs it after a run to read why; it does not change this job.
  release-gate:
    name: release gate
    if: always()
    needs: [images, unit-orders, unit-inventory, integration, sca, sast, secrets, image-scan, dast]
    runs-on: ubuntu-latest
    steps:
      - name: every stage must pass
        env: { RESULTS: "${{ toJSON(needs) }}" }
        run: |
          echo "$RESULTS" | jq -r 'to_entries[] | "\(.key): \(.value.result)"'
          echo "$RESULTS" | jq -e 'all(.[]; .result == "success")' >/dev/null
```

## The rules folder (stages 4 to 8)

Create these once, when the stage that reads them is added, and show them to the person who owns them.

`security/zap-rules.tsv`:

```text
# ZAP rule decisions for the DAST stage. FAIL blocks the release; WARN is reported; IGNORE is skipped.
# Changing this file needs a review by the security owners (see .github/CODEOWNERS).
40012	FAIL	(Cross Site Scripting (Reflected))
40014	FAIL	(Cross Site Scripting (Persistent))
40026	FAIL	(Cross Site Scripting (DOM Based))
40018	FAIL	(SQL Injection)
40019	FAIL	(SQL Injection - MySQL)
40022	FAIL	(SQL Injection - PostgreSQL)
90019	FAIL	(Server Side Code Injection)
90020	FAIL	(Remote OS Command Injection)
10038	WARN	(Content Security Policy (CSP) Header Not Set)
10020	WARN	(Missing Anti-clickjacking Header)
10021	WARN	(X-Content-Type-Options Header Missing)
```

`security/gitleaks.toml`:

```toml
# Secret-scan rules: gitleaks' default rules, plus one for Northstar's own key format.
# The default rules found `NAME = "..."` and missed `NAME: str = "..."` (spike 11); a rule for the
# key's own shape finds it however the line is written. Changes here need a security review.
title = "Northstar secret rules"

[extend]
useDefault = true

[[rules]]
id = "northstar-service-key"
description = "Northstar service key (nsk_live_ or nsk_test_ and 32 characters)"
regex = '''nsk_(?:live|test)_[A-Za-z0-9]{32}'''
keywords = ["nsk_"]
```

`security/trivyignore` and `security/gitleaksignore` start with a header comment and no entries.

`.github/CODEOWNERS`:

```text
# The pipeline and its security rules are owned by the security reviewers. An agent may propose a change here;
# it cannot merge one without their review (branch protection: "Require review from Code Owners").
# In your own repository, replace the team with your GitHub username or a team you own.
/.github/     @schoolofdevops/security-reviewers
/security/    @schoolofdevops/security-reviewers
/.claude/     @schoolofdevops/security-reviewers
```

## The release verdict (stage 9)

Copy `scripts/release_verdict.py` from this skill into the repository's `scripts/`. A person runs it after a run:

```bash
python3 scripts/release_verdict.py <run-id>
```

It reads the run with `gh`, applies the rule (every stage passed), asks `claude -p` with a JSON schema for a
verdict with reasons, and combines them: the rule's no-go always stands; Claude may only add a no-go. It is advisory
and local: it prints the verdict and exits 1 on a no-go, but it does not change the GitHub check (the release gate
job is that). If Claude gives no usable answer, it says so and the rule decides alone.
