"""Task API: a small REST service with metrics, structured logs and tracing."""
import json
import logging
import os
import re
import sys
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

SERVICE_NAME = os.getenv("SERVICE_NAME", "task-api")
VERSION = os.getenv("APP_VERSION", "1.0.0")

# ---------- Logs: one JSON object per line, with the trace id when there is one ----------
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": datetime.now(UTC).isoformat(), "level": record.levelname,
                 "service": SERVICE_NAME, "msg": record.getMessage()}
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            entry["trace_id"], entry["span_id"] = format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry)

handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
log = logging.getLogger(SERVICE_NAME)
log.handlers, log.propagate = [handler], False
log.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# ---------- Metrics (Prometheus) ----------
REQUESTS = Counter("http_requests_total", "Total HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Request latency in seconds", ["method", "path"])
TASKS = Gauge("tasks_total", "Number of tasks currently stored")

# ---------- Tracing (OpenTelemetry, exported over OTLP to Jaeger when configured) ----------
provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME, "service.version": VERSION}))
if os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(SERVICE_NAME)

app = FastAPI(title="Task API", version=VERSION, description="A small to-do REST API for the DevOps project.")
REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "X-Frame-Options": "DENY",
                    "Cross-Origin-Resource-Policy": "same-origin"}

@app.middleware("http")
async def observe(request: Request, call_next):
    """Time, count and log every request as JSON; add a request id and security headers."""
    rid = request.headers.get("x-request-id", "")
    rid = rid if REQUEST_ID.match(rid) else uuid.uuid4().hex
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error", extra={"fields": {"path": request.url.path, "request_id": rid}})
        response = JSONResponse({"detail": "Internal server error"}, status_code=500)
    duration = time.perf_counter() - start
    route = request.scope.get("route")
    path = route.path if route else "unmatched"  # route template keeps label cardinality low
    REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    LATENCY.labels(request.method, path).observe(duration)
    response.headers.update({"X-Request-ID": rid, **SECURITY_HEADERS})
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    status = response.status_code
    level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 else logging.INFO
    log.log(level, "request", extra={"fields": {
        "request_id": rid, "method": request.method, "path": request.url.path, "status": status,
        "duration_ms": round(duration * 1000, 2), "client": request.client.host if request.client else None}})
    return response

# ---------- Domain: an in-memory to-do list ----------
class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    done: bool = False

class Task(TaskIn):
    id: int

tasks: dict[int, Task] = {}
next_id = 1

def get_or_404(task_id: int) -> Task:
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return tasks[task_id]

@app.get("/")
async def root():
    return {"service": SERVICE_NAME, "version": VERSION, "docs": "/docs"}

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.get("/tasks", response_model=list[Task])
async def list_tasks(done: bool | None = None):
    return [t for t in tasks.values() if done is None or t.done == done]

@app.post("/tasks", response_model=Task, status_code=201)
async def create_task(body: TaskIn):
    global next_id
    with tracer.start_as_current_span("store.insert") as span:  # custom child span, visible in Jaeger
        task = tasks[next_id] = Task(id=next_id, **body.model_dump())
        next_id += 1
        span.set_attribute("task.id", task.id)
    TASKS.set(len(tasks))
    log.info("task created", extra={"fields": {"task_id": task.id}})
    return task

@app.get("/tasks/{task_id}", response_model=Task)
async def read_task(task_id: int):
    return get_or_404(task_id)

@app.put("/tasks/{task_id}", response_model=Task)
async def update_task(task_id: int, body: TaskIn):
    get_or_404(task_id)
    tasks[task_id] = Task(id=task_id, **body.model_dump())
    return tasks[task_id]

@app.delete("/tasks/{task_id}", status_code=204)
async def delete_task(task_id: int):
    get_or_404(task_id)
    del tasks[task_id]
    TASKS.set(len(tasks))
    return Response(status_code=204)

FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
