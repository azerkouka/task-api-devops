# Task API — DevOps end-to-end project

A small to-do REST API (FastAPI, Python 3.13) taken through the full DevOps cycle:
tests → CI/CD → security scans → Docker image → Kubernetes, with metrics, structured logs and tracing.

| Area | Tooling |
|---|---|
| API | FastAPI + Uvicorn ([app/main.py](app/main.py), under 150 lines) |
| Tests / lint | pytest + coverage, ruff |
| CI/CD | GitHub Actions ([.github/workflows/ci-cd.yml](.github/workflows/ci-cd.yml)) |
| Security | SAST: Bandit + pip-audit · Image scan: Trivy · DAST: OWASP ZAP API scan |
| Container | Multi-stage Dockerfile, non-root user, healthcheck · Docker Compose |
| Observability | Prometheus metrics (`/metrics`), Grafana dashboard, JSON logs, OpenTelemetry traces in Jaeger |
| Orchestration | Kubernetes manifests with Kustomize ([k8s/](k8s/)) — minikube, kind or Docker Desktop |

## Architecture

```
            ┌──────────────── Kubernetes namespace "task-api" ────────────────┐
 client ──► │ Service (NodePort 30080) ──► Deployment task-api (FastAPI pod)  │
            │                                  │ /metrics      │ OTLP traces  │
            │                    Prometheus ◄──┘               └──► Jaeger    │
            └─────────────────────────────────────────────────────────────────┘
 GitHub push ─► Actions: lint+test ─► SAST ─► build + Trivy ─► push Docker Hub ─► kind deploy ─► ZAP DAST
```

## API

| Method | Path | Description |
|---|---|---|
| GET | `/` | Service info |
| GET | `/health` | Liveness/readiness check |
| GET | `/metrics` | Prometheus metrics |
| GET | `/tasks?done=true` | List tasks (optional filter) |
| POST | `/tasks` | Create a task `{"title": "...", "done": false}` |
| GET | `/tasks/{id}` | Read a task |
| PUT | `/tasks/{id}` | Replace a task |
| DELETE | `/tasks/{id}` | Delete a task |

Interactive docs: `http://localhost:8000/docs` (OpenAPI spec at `/openapi.json`).

### Examples

```bash
curl -X POST http://localhost:8000/tasks -H "Content-Type: application/json" -d '{"title":"Write the report"}'
# {"title":"Write the report","done":false,"id":1}

curl http://localhost:8000/tasks
curl -X PUT http://localhost:8000/tasks/1 -H "Content-Type: application/json" -d '{"title":"Write the report","done":true}'
curl http://localhost:8000/tasks?done=true
curl -X DELETE http://localhost:8000/tasks/1        # 204
curl -i http://localhost:8000/tasks/1               # 404 {"detail":"Task not found"}
```

PowerShell users: use `curl.exe` and escape the JSON quotes, or use `Invoke-RestMethod`:

```powershell
Invoke-RestMethod -Method Post -Uri http://localhost:8000/tasks -ContentType application/json -Body '{"title":"Write the report"}'
```

> Tasks are kept in memory: they are lost on restart, and the Deployment runs a single replica so all requests see the same data.

## 1. Run locally (Python)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

Run the checks the pipeline runs:

```bash
ruff check .
pytest --cov=app
bandit -r app
pip-audit -r requirements.txt
```

## 2. Docker

```bash
docker build -t task-api:local .
docker run --rm -p 8000:8000 task-api:local
```

Published image: `docker pull <DOCKERHUB_USER>/task-api:latest` (pushed by CI on every merge to `main`).

## 3. Docker Compose (API + Prometheus + Grafana + Jaeger)

```bash
docker compose up -d --build
# Ports 8000/3000/9090 already taken? Pick others:  API_PORT=18000 GRAFANA_PORT=13000 docker compose up -d --build
```

| URL | What |
|---|---|
| http://localhost:8000/docs | API (Swagger UI) |
| http://localhost:8000/metrics | Raw metrics |
| http://localhost:9090 | Prometheus (try `rate(http_requests_total[1m])`) |
| http://localhost:3000/d/task-api | Grafana dashboard "Task API" (anonymous view, or admin/admin) |
| http://localhost:16686 | Jaeger UI (service `task-api`) |

Generate some traffic so the dashboard has data:

```bash
for i in $(seq 1 50); do curl -s -X POST localhost:8000/tasks -H 'Content-Type: application/json' -d '{"title":"t'$i'"}' >/dev/null; curl -s localhost:8000/tasks/999 >/dev/null; done
docker compose logs api | tail -5     # JSON logs
docker compose down
```

## 4. Kubernetes (minikube / kind / Docker Desktop)

1. Point the manifests at your image: in [k8s/kustomization.yaml](k8s/kustomization.yaml) set
   `newName: docker.io/<DOCKERHUB_USER>/task-api`. To use a locally built image instead, keep `task-api`
   and load it into the cluster (`kind load docker-image task-api:latest` or `minikube image load task-api:latest`).
2. Deploy:

```bash
kubectl apply -k k8s/
kubectl -n task-api rollout status deployment/task-api
kubectl -n task-api get pods,svc
```

3. Reach the services:

```bash
kubectl -n task-api port-forward svc/task-api 8080:80        # API  → http://localhost:8080
kubectl -n task-api port-forward svc/jaeger 16686:16686      # Jaeger
kubectl -n task-api port-forward svc/prometheus 9090:9090    # Prometheus
kubectl -n task-api logs deploy/task-api -f                   # JSON logs
# minikube only: minikube service task-api -n task-api --url
```

Clean up: `kubectl delete -k k8s/`

## 5. CI/CD pipeline

[.github/workflows/ci-cd.yml](.github/workflows/ci-cd.yml) runs on every pull request and every push to `main`:

1. **test** — ruff lint, pytest with coverage, check that `app/main.py` stays under 150 lines.
2. **sast** — Bandit (code) and pip-audit (dependencies). Reports are uploaded as artifacts.
3. **build** — Docker build, Trivy scan of the image, then push `latest` and `sha-<commit>` to Docker Hub (`main` only).
4. **deploy-and-dast** — creates a kind cluster, deploys `k8s/`, smoke-tests the API, runs an
   OWASP ZAP API scan from the OpenAPI spec, and uploads the ZAP report and sample logs.

Required repository secrets (Settings → Secrets and variables → Actions):

| Secret | Value |
|---|---|
| `DOCKERHUB_USERNAME` | your Docker Hub user name |
| `DOCKERHUB_TOKEN` | a Docker Hub access token (Account settings → Personal access tokens, Read & Write) |

## 6. Observability

- **Metrics**: `http_requests_total{method,path,status}`, `http_request_duration_seconds` (histogram), `tasks_total`.
  The `path` label uses the route template (`/tasks/{task_id}`), not the raw URL, so it does not explode in cardinality.
- **Logs**: one JSON line per request and per error, with `request_id`, `method`, `path`, `status`, `duration_ms`
  and the `trace_id`, so a log line can be matched to its trace in Jaeger.
  ```json
  {"ts": "2026-12-17T15:10:02.114+00:00", "level": "WARNING", "service": "task-api", "msg": "request", "trace_id": "4bf92f35…", "span_id": "00f067aa…", "request_id": "9c1e…", "method": "GET", "path": "/tasks/999", "status": 404, "duration_ms": 0.91, "client": "172.18.0.1"}
  ```
- **Tracing**: OpenTelemetry auto-instruments every FastAPI request, and `POST /tasks` adds a custom `store.insert`
  span. Spans go to Jaeger over OTLP/HTTP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Each response carries an
  `X-Request-ID` header (taken from the request if valid, otherwise generated).

## 7. Security

- **SAST**: Bandit on `app/`, pip-audit on `requirements.txt`, Trivy on the built image.
- **DAST**: OWASP ZAP `zap-api-scan.py` against the API running in Kubernetes, driven by `/openapi.json`.
- **Hardening**: non-root container (UID 10001), read-only root filesystem, all Linux capabilities dropped,
  seccomp `RuntimeDefault`, input validation (title 1–200 chars), security headers
  (`X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `Cross-Origin-Resource-Policy`, `Cache-Control: no-store`).

## Project layout

```
app/main.py                 the API (metrics, logs, tracing included)
tests/test_main.py          unit tests
Dockerfile, .dockerignore   container image
docker-compose.yml          local stack with Prometheus, Grafana, Jaeger
monitoring/                 Prometheus config, Grafana datasources + dashboard
k8s/                        namespace, deployment, service, Jaeger + Prometheus, kustomization
.github/workflows/ci-cd.yml pipeline
.github/                    issue and pull request templates
docs/REPORT.md              final report
docs/GITHUB_WORKFLOW.md     issues / branches / PRs / peer review plan
```
