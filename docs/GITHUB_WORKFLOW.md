# GitHub workflow: issues, branches, pull requests, peer review

The grade for this part (10%) comes from visible history on GitHub: one issue per task, one branch and one
pull request per issue, CI running on every PR, and at least one review exchange with a classmate.

## 1. Create the repository and the issues

1. Create an empty public repo on GitHub, for example `task-api-devops` (no README, no .gitignore).
2. Add the secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (Settings → Secrets and variables → Actions).
3. Create these issues (Issues → New issue → "Task" template). Optionally add them to a GitHub Project board
   (columns *Todo / In progress / Done*).

| # | Issue title | Branch | Files |
|---|---|---|---|
| 1 | Write the Task REST API with tests | `feat/api` | `app/`, `tests/`, `requirements*.txt`, `pyproject.toml` |
| 2 | Containerize the API (Dockerfile + Compose) | `feat/docker` | `Dockerfile`, `.dockerignore`, `docker-compose.yml` |
| 3 | Kubernetes manifests | `feat/k8s` | `k8s/` |
| 4 | CI/CD pipeline: tests, SAST, build, deploy, DAST | `ci/pipeline` | `.github/workflows/ci-cd.yml` |
| 5 | Observability: Prometheus, Grafana, Jaeger | `feat/observability` | `monitoring/` |
| 6 | Documentation and final report | `docs/readme-report` | `README.md`, `docs/` |

## 2. One branch and one PR per issue

The bootstrap commit goes straight to `main`; everything else goes through PRs.

```bash
git init -b main
git add .gitignore .github/pull_request_template.md .github/ISSUE_TEMPLATE
git commit -m "Initial commit: repo templates"
git remote add origin https://github.com/<you>/task-api-devops.git
git push -u origin main
```

Then for each row of the table (example for issue #1):

```bash
git switch -c feat/api
git add app tests requirements.txt requirements-dev.txt pyproject.toml
git commit -m "Add Task REST API with unit tests (closes #1)"
git push -u origin feat/api
```

Open the PR on GitHub, write "Closes #1" in the description, wait for CI to go green, merge, then:

```bash
git switch main && git pull
```

Merge in table order: the pipeline (#4) needs the Dockerfile and `k8s/` that #2 and #3 add,
so it passes on its own PR, and #5 and #6 then show green CI checks.

## 3. Peer review exchange

- Ask a classmate to review one of your PRs (Reviewers → add their GitHub user) and review one of theirs.
- **You are graded on the feedback you give.** Good review comments are specific, explain *why*, and suggest a fix.
  Comment on lines (Files changed → `+` on a line), then submit as *Comment* or *Request changes*.

Example comments you can adapt:

- "In `Dockerfile`, the image runs as root. Consider `USER 10001` after copying the app, so a compromised
  process cannot write to system paths."
- "`/metrics` labels use the raw URL (`/items/123`). Each ID creates a new time series; using the route template
  (`/items/{id}`) keeps Prometheus cardinality bounded."
- "Nice use of readiness probes. Could you add resource requests/limits so the scheduler can place the pod and
  a memory leak cannot starve the node?"
- "The test for DELETE only checks the status code; checking that a following GET returns 404 would prove the
  item was really removed."
- "Small one: the README shows `curl` with single quotes, which fails in PowerShell. Maybe add a
  `Invoke-RestMethod` example for Windows users."

Reply to the comments you receive, push fixes as new commits on the same branch, then merge.
