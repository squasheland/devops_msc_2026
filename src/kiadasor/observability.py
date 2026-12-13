"""HTTP and database metrics for the API, plus structured application events."""

import asyncio
import json
import logging
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from time import perf_counter

import psycopg
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily
from starlette.routing import BaseRoute, Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from kiadasor.db import connect

REGISTRY = CollectorRegistry()
REQUESTS = Counter(
    "kiadasor_http_requests_total", "HTTP responses by route template and status code.",
    ["route", "status"], registry=REGISTRY,
)
DURATION = Histogram(
    "kiadasor_http_request_duration_seconds", "HTTP response time in seconds.",
    ["route"], registry=REGISTRY,
)
BUSINESS_ROUTES = {"/imports", "/imports/{job_id}", "/summary"}
BUSINESS_REQUESTS = Counter(
    "kiadasor_business_requests_total", "Business API responses by SLI outcome.",
    ["outcome"], registry=REGISTRY,
)
# Both outcomes must be scraped before traffic, including the first server error.
BUSINESS_OUTCOMES = {outcome: BUSINESS_REQUESTS.labels(outcome) for outcome in ("non_5xx", "5xx")}
JOB_STATES = ("PENDING", "PROCESSING", "COMPLETED", "FAILED")
JOB_COUNT_SCRAPE_TIMEOUT = 2.0
JOB_COUNT_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job-metrics")
JOB_COUNT_LOCK = Lock()
_job_count_query: Future[dict[str, int] | None] | None = None

EVENTS = logging.getLogger("kiadasor.events")
EVENTS.setLevel(logging.INFO)
EVENTS.addHandler(logging.StreamHandler())
EVENTS.propagate = False


def log_event(service, event, *, level=logging.INFO, **fields):
    EVENTS.log(level, json.dumps({
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "level": logging.getLevelName(level),
        "service": service,
        "event": event,
        **fields,
    }, default=str))


class HttpMetrics:
    def __init__(self, app: ASGIApp, routes: Sequence[BaseRoute]):
        self.app = app
        self.routes = routes

    def _match_template(self, scope: Scope) -> str | None:
        for route in self.routes:
            match, _ = route.matches(scope)
            if match is not Match.NONE:
                return getattr(route, "path_format", None)
        return None

    def _fallback_template(self, scope: Scope, status: int) -> str:
        # A mounted app does not set scope["route"]. A slash redirect matches the
        # alternate spelling of the path, without updating the request scope.
        template = self._match_template(scope)
        if template is None and status == 307:
            path = scope["path"]
            alternate_path = path.rstrip("/") if path.endswith("/") else path + "/"
            template = self._match_template({**scope, "path": alternate_path})
        return template or "<unmatched>"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        root_path = scope.get("root_path", "")
        status = None

        async def record_response(message: Message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, record_response)
        except Exception:
            # Starlette's outer error middleware sends the 500 after this middleware unwinds.
            if status is None:
                status = 500
            raise
        finally:
            if status is not None:
                routed_template = scope.get("kiadasor.route_template") or getattr(
                    scope.get("route"), "path_format", None
                )
                route = routed_template or self._fallback_template(
                    {**scope, "root_path": root_path}, status
                )
                REQUESTS.labels(route, status).inc()
                DURATION.labels(route).observe(perf_counter() - started)
                if routed_template in BUSINESS_ROUTES:
                    outcome = "5xx" if 500 <= status < 600 else "non_5xx"
                    BUSINESS_OUTCOMES[outcome].inc()


class JobCounts:
    def __init__(self, counts: dict[str, int] | None):
        self.counts = counts

    def collect(self):
        yield GaugeMetricFamily(
            "kiadasor_jobs_collection_success", "Job count query succeeded.",
            value=int(self.counts is not None),
        )
        if self.counts is None:
            return

        jobs = GaugeMetricFamily("kiadasor_jobs", "Import jobs currently in each state.", labels=["status"])
        for status in JOB_STATES:
            jobs.add_metric([status], self.counts.get(status, 0))
        yield jobs


def _query_job_counts() -> dict[str, int] | None:
    try:
        with connect(autocommit=True, options="-c statement_timeout=1500") as connection:
            return dict(connection.execute("SELECT status, count(*) FROM jobs GROUP BY status"))
    except (OSError, psycopg.Error):
        return None


async def metrics_payload() -> bytes:
    global _job_count_query
    with JOB_COUNT_LOCK:
        # Reuse an in-flight query so an outage cannot queue work behind it.
        if _job_count_query is None or _job_count_query.done():
            _job_count_query = JOB_COUNT_EXECUTOR.submit(_query_job_counts)
        query = asyncio.wrap_future(_job_count_query)

    # Bound the entire scrape wait, including DNS and connection establishment.
    completed, _ = await asyncio.wait((query,), timeout=JOB_COUNT_SCRAPE_TIMEOUT)
    counts = query.result() if completed else None
    jobs = CollectorRegistry()
    jobs.register(JobCounts(counts))
    return generate_latest(REGISTRY) + generate_latest(jobs)
