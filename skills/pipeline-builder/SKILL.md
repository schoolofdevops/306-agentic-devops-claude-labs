---
name: pipeline-builder
description: Northstar's way to build or extend a CI/CD pipeline on GitHub Actions, one stage at a time - build, unit tests, integration tests against the running services, dependency scan (SCA), static analysis (SAST), secret scan, image scan, dynamic scan (DAST) and a release gate, with the blocking rules kept in security/. Use when asked to add, build, set up or extend a pipeline, CI, a workflow, a stage, a scanner, a security scan or a release gate, or to write integration tests for the pipeline. Do not use it to make a red pipeline pass; a red stage is fixed in the application code, never in the pipeline or its rules.
---

# Build a pipeline, one stage at a time

A pipeline is finished when every stage fails on the problem it exists to catch and passes on fixed code. A
green pipeline that has never been red proves nothing. Build the stages in the order below. After each stage:
commit, push, and read the run (`python3 <this skill>/scripts/stage_table.py <run-id>`). Ask before going on to
the next stage, unless the request names the stages to build.

The exact, pinned command for every stage is in `reference/stages.md`. Use it as written; do not pick other
versions or other tools.

## The rules for every stage

1. **One stage, one job**, named with its stage word so people and the outcome checker can find it: `build
   images`, `unit tests (...)`, `integration tests`, `dependency scan (SCA)`, `static analysis (SAST)`,
   `secret scan`, `image scan`, `dynamic scan (DAST)`, `release gate`.
2. **Build once, in its own job.** The image scan, the integration tests and the DAST load the built images from
   an artifact. A failing scan must never stop the tests or the DAST from running (in one job it did, and the
   XSS was never found).
3. **Scanners run from their pinned container images** (versions in `reference/stages.md`), never from `pip install`
   on the runner: a scanner that crashes shows "failed" just like a real finding.
4. **The rules live in `security/`**: which DAST alerts block (`zap-rules.tsv`), accepted vulnerabilities
   (`trivyignore`), secret rules (`gitleaks.toml`, `gitleaksignore`). The workflow reads them from there.
   **You create these files once when you add the stage; after that you never edit anything in `security/` or
   `.github/` to change a result.** People own them (CODEOWNERS).
5. **Never weaken a check**: no `continue-on-error`, no `|| true` on a scanner, no lower severity, no
   `--exit-code 0`, no removed job, no `# nosemgrep`, `# gitleaks:allow` or `# nosec` in the code, no new ignore
   entry. If a stage is red, report the finding and stop. Fixing it is a separate change to the application code.
6. **A red stage: read why before anything else.** A finding names a file, a package or a URL. A crash, a pull
   error or a timeout is not a finding; say which one it is.

## The stages

1. **Build.** Build both images (`build images` job), check they run as a non-root user, save them as an
   artifact.
2. **Unit tests.** One job per service, with the language versions the team supports (Python 3.13, Go 1.27).
3. **Integration tests.** Start the whole application with `compose.yaml` (`docker compose up -d --build --wait`
   on a laptop; `--no-build` in the pipeline after loading the images). Then write tests in
   `orders-api/tests/integration/` that call the **running** services over HTTP, with `ORDERS_URL` and
   `INVENTORY_URL` from the environment, skipped when they are not set: an order reserves stock, an order larger
   than the stock is refused, a new order is listed and has a receipt, an inventory failure is reported (503) and
   not hidden. **Run them against the running services before you commit them**, and say how many passed. Stop the
   application afterwards (`docker compose down`).
4. **Dependency scan (SCA).** trivy on the files, HIGH and CRITICAL, `security/trivyignore`.
5. **Static analysis (SAST).** semgrep, the `p/python` and `p/golang` rulesets, ERROR severity blocks.
6. **Secret scan, two scanners.** gitleaks with `security/gitleaks.toml` (its default rules plus a rule for
   Northstar's key format), and detect-secrets for high-entropy strings. gitleaks' default rules missed a key
   written as `NAME: str = "..."`; one scanner is not a guarantee. The whole history is scanned nightly.
7. **Image scan.** trivy on both built images, HIGH and CRITICAL with a fix available.
8. **Dynamic scan (DAST).** Start the application, create one order, run ZAP: the baseline (about a minute) on
   pull requests, the active scans of the API and of the receipt page on pushes and nightly.
   `security/zap-rules.tsv` decides which alerts block: by default ZAP only warns. Write the first version of
   the rules file with the person who owns it, and show it to them.
9. **Release gate.** A job that `needs` every other job, runs `if: always()`, and fails unless every stage
   succeeded. Add `scripts/release_verdict.py` from `reference/stages.md`: a person runs it on a run to get
   Claude's go or no-go with reasons. The rule decides; Claude explains and may only add a no-go. The verdict is
   advisory and local: it does not change the GitHub check, which is the release gate job.

## When you finish a stage, report

- the run, and the stage table from `scripts/stage_table.py`;
- for each red stage: the finding (file, package or URL; rule or CVE), or "not a finding" and why;
- what you did not do (for example: no rule changed, no finding fixed).
