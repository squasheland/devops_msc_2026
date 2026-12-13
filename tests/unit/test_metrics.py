from threading import Event
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient

from kiadasor import api, observability

CLIENT = TestClient(api.app, raise_server_exceptions=False)
REGISTRY = observability.REGISTRY


def sample(metric, **labels):
    return REGISTRY.get_sample_value(metric, labels) or 0


def database_unavailable(**_options):
    raise psycopg.OperationalError("test database unavailable")


def test_business_responses_include_first_500_and_early_413(monkeypatch):
    monkeypatch.setattr(api, "connect", database_unavailable)
    non_5xx = sample("kiadasor_business_requests_total", outcome="non_5xx")
    errors = sample("kiadasor_business_requests_total", outcome="5xx")
    summary_errors = sample("kiadasor_http_requests_total", route="/summary", status="500")
    oversized = sample("kiadasor_http_requests_total", route="/imports", status="413")
    duration = sample("kiadasor_http_request_duration_seconds_count", route="/summary")

    assert CLIENT.get("/health").status_code == 503
    assert CLIENT.get("/summary?month=2026-12").status_code == 500
    assert CLIENT.post("/imports", content=b"x" * (api.MAX_UPLOAD_REQUEST_BYTES + 1)).status_code == 413

    assert sample("kiadasor_business_requests_total", outcome="non_5xx") == non_5xx + 1
    assert sample("kiadasor_business_requests_total", outcome="5xx") == errors + 1
    assert sample("kiadasor_http_requests_total", route="/summary", status="500") == summary_errors + 1
    assert sample("kiadasor_http_requests_total", route="/imports", status="413") == oversized + 1
    assert sample("kiadasor_http_request_duration_seconds_count", route="/summary") == duration + 1


def test_metrics_use_route_templates_and_report_zero_job_states(monkeypatch):
    database = MagicMock()
    connection = database.return_value.__enter__.return_value
    connection.execute.return_value = [("PENDING", 2)]
    monkeypatch.setattr(observability, "connect", database)

    job_id = uuid4()
    before = sample("kiadasor_http_requests_total", route="/imports/{job_id}", status="422")
    assert CLIENT.get(f"/imports/{job_id}x").status_code == 422
    assert CLIENT.get(f"/missing/{job_id}").status_code == 404

    response = CLIENT.get("/metrics")
    assert response.status_code == 200
    assert sample("kiadasor_http_requests_total", route="/imports/{job_id}", status="422") == before + 1
    assert str(job_id) not in response.text
    for status in ("PROCESSING", "COMPLETED", "FAILED"):
        assert f'kiadasor_jobs{{status="{status}"}} 0.0' in response.text
    assert 'kiadasor_jobs{status="PENDING"} 2.0' in response.text


def test_mounts_and_slash_redirects_use_route_templates():
    assets = sample("kiadasor_http_requests_total", route="/assets/{path}", status="200")
    redirects = sample("kiadasor_http_requests_total", route="/summary", status="307")
    unmatched = sample("kiadasor_http_requests_total", route="<unmatched>", status="404")
    business = sample("kiadasor_business_requests_total", outcome="non_5xx")

    assert CLIENT.get("/assets/styles.css").status_code == 200
    assert CLIENT.get("/summary/?month=2026-12", follow_redirects=False).status_code == 307
    assert CLIENT.get("/missing").status_code == 404

    assert sample("kiadasor_http_requests_total", route="/assets/{path}", status="200") == assets + 1
    assert sample("kiadasor_http_requests_total", route="/summary", status="307") == redirects + 1
    assert sample("kiadasor_http_requests_total", route="<unmatched>", status="404") == unmatched + 1
    assert sample("kiadasor_business_requests_total", outcome="non_5xx") == business


def test_scrape_keeps_http_metrics_when_database_is_unavailable(monkeypatch):
    monkeypatch.setattr(observability, "connect", database_unavailable)
    assert CLIENT.get("/").status_code == 200
    response = CLIENT.get("/metrics")
    assert response.status_code == 200
    assert "kiadasor_jobs_collection_success 0.0" in response.text
    assert 'kiadasor_http_requests_total{route="/",status="200"}' in response.text
    assert "kiadasor_jobs{" not in response.text


def test_scrape_times_out_without_queuing_another_database_query(monkeypatch):
    release = Event()
    database = MagicMock()
    connection = database.return_value.__enter__.return_value

    def blocked_query(_sql):
        assert release.wait(timeout=5)
        return [("PENDING", 1)]

    connection.execute.side_effect = blocked_query
    monkeypatch.setattr(observability, "connect", database)
    monkeypatch.setattr(observability, "JOB_COUNT_SCRAPE_TIMEOUT", 0.05)

    assert CLIENT.get("/").status_code == 200
    try:
        for _ in range(2):
            response = CLIENT.get("/metrics")
            assert response.status_code == 200
            assert "kiadasor_jobs_collection_success 0.0" in response.text
            assert 'kiadasor_http_requests_total{route="/",status="200"}' in response.text
            assert "kiadasor_jobs{" not in response.text
        database.assert_called_once_with(autocommit=True, options="-c statement_timeout=1500")
    finally:
        release.set()
        observability._job_count_query.result(timeout=2)
