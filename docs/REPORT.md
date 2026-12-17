# Task API — DevOps Project Final Report

**Author:** _your name_ · **Repository:** _https://github.com/&lt;you&gt;/task-api-devops_ · **Image:** _docker.io/&lt;you&gt;/task-api_

## 1. Goal and architecture

The project takes a small REST API from code to a monitored, scanned deployment on Kubernetes.
The service is a to-do list API written in **Python 3.13 with FastAPI**: CRUD on `/tasks`, a `/health` probe,
and a `/metrics` endpoint. It fits in 147 lines (the pipeline fails if it reaches 150), including the observability code.
Tasks are stored in memory to keep the focus on the DevOps chain. For the same reason the Deployment runs one replica:
several pods would each hold different data. A real version would add a database (PostgreSQL) and scale out.

```
GitHub (issues → branch → PR → review → merge)
   └─► GitHub Actions: lint + tests ─► SAST ─► build + Trivy ─► push Docker Hub ─► deploy on kind + ZAP DAST
Kubernetes namespace task-api:  Service (NodePort) ─► task-api pod ─► Prometheus (metrics) / Jaeger (traces)
Local: docker compose = API + Prometheus + Grafana + Jaeger
```

## 2. Tools

| Need | Choice | Why |
|---|---|---|
| API framework | FastAPI + Uvicorn | Validation with Pydantic and an OpenAPI spec for free, which the DAST scan reuses |
| Tests / quality | pytest (12 tests, 95% coverage), ruff | Fast, run on every PR |
| CI/CD | GitHub Actions | Built into GitHub, free for public repos |
| Container | Docker multi-stage build, Compose | Small image without build tools, one command for the full local stack |
| Registry | Docker Hub | Tags `latest` and `sha-<commit>` for traceability and rollback |
| Orchestration | Kubernetes (kind in CI; minikube / Docker Desktop locally), Kustomize | Same manifests everywhere; Kustomize swaps the image name without editing YAML |
| Observability | prometheus_client, Grafana, OpenTelemetry, Jaeger | Open standards, all run as containers |
| Security | Bandit, pip-audit, Trivy, OWASP ZAP | Free and scriptable in CI |

## 3. CI/CD pipeline

Four jobs run on every pull request and on every push to `main`:

1. **test**: ruff, pytest with coverage, size check of `app/main.py`.
2. **sast**: Bandit fails the build on medium or higher findings; pip-audit fails on known-vulnerable dependencies.
3. **build**: Docker build, Trivy scan (HIGH/CRITICAL), push to Docker Hub only from `main`, using a Docker Hub
   access token stored as a GitHub secret.
4. **deploy-and-dast**: creates a throw-away **kind** cluster, applies `k8s/`, waits for the rollout, smoke-tests
   the API, then runs the ZAP scan against the deployed service. Reports and sample logs are kept as artifacts.

Every PR is therefore tested, scanned and deployed before it is merged.
_Screenshot: the Actions run with four green jobs._

## 4. Observability

- **Metrics**: `http_requests_total{method,path,status}`, the latency histogram `http_request_duration_seconds`
  and the gauge `tasks_total`. The `path` label is the route template (`/tasks/{task_id}`), so the number of time
  series does not grow with every ID. Prometheus scrapes every 5 s. A provisioned Grafana dashboard shows request
  rate, p50/p95 latency, responses by status code, error rate and the number of tasks.
- **Logs**: one JSON line per request (method, path, status, duration, client, request id). The level follows the
  status (INFO, WARNING for 4xx, ERROR for 5xx), and unhandled exceptions are logged with their stack trace.
- **Tracing**: OpenTelemetry instruments every request and exports spans over OTLP to Jaeger. `POST /tasks` adds a
  custom `store.insert` child span. Each log line carries the `trace_id`, so a log entry leads to its trace.

_Screenshots: `/metrics` output, the Grafana dashboard, a Jaeger trace for `POST /tasks`, sample JSON logs._

## 5. Security

- **SAST**: Bandit reports no issues on `app/`, and pip-audit finds no known vulnerabilities in the dependencies.
  Trivy scans the final image for OS and library CVEs.
- **DAST**: OWASP ZAP `zap-api-scan.py` imports `/openapi.json` and attacks every endpoint (injection, error
  disclosure, header checks). The API sends `X-Content-Type-Options`, `X-Frame-Options`,
  `Content-Security-Policy` and `Cache-Control: no-store`, which ZAP's passive header rules check for.
  The first scan gave 0 FAIL, 1 WARN, 119 PASS. The warning was a missing `Cross-Origin-Resource-Policy` header.
  After adding it, the rescan gave **0 FAIL, 0 WARN, 120 PASS**.
- **Hardening**: input validation (title 1–200 characters, 422 otherwise), the `X-Request-ID` header is accepted
  only if it matches a strict pattern, the container runs as UID 10001 with a read-only root filesystem, all
  capabilities dropped and the seccomp `RuntimeDefault` profile, and the pod has CPU/memory limits.

## 6. Kubernetes setup

Namespace `task-api` with: the API **Deployment** (readiness and liveness probes on `/health`, resource requests
and limits, Prometheus annotations), a **NodePort Service** (port 80 → 8000, node port 30080), and Jaeger and
Prometheus Deployments with their Services and a ConfigMap for the scrape config. One command deploys it all:
`kubectl apply -k k8s/`. The image name is set in `kustomization.yaml`.

_Screenshot: `kubectl -n task-api get pods,svc` and a request through the Service._

## 7. Lessons learned

- **Shift left pays off.** Running Bandit, Trivy and ZAP on every PR turns security into routine feedback,
  not a final audit, and a failing scan blocks the merge instead of surfacing after release.
- **Metric label cardinality matters.** Using the raw URL as a label would create one time series per task ID;
  the route template fixes this.
- **Link the three signals.** Adding the trace id to every log line connects a slow request in Grafana to its
  logs and its trace in Jaeger.
- **Ephemeral clusters make deployment testable.** kind in CI checks that the manifests, probes and image
  actually work together, not only that the code compiles.
- **State limits scaling.** The in-memory store is why the API runs one replica. Moving state to a database is
  the next step before scaling horizontally.
- **Local environment surprises.** Other services were already using ports 8000 and 3000 on the dev machine, so
  the Compose ports became configurable (`API_PORT`, `GRAFANA_PORT`).
