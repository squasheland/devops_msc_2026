import os
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import httpx
import pytest


SAMPLES = Path(__file__).resolve().parents[2] / "samples"
JOB_TIMEOUT_SECONDS = 15


@pytest.fixture
def client():
    base_url = os.getenv("KIADASOR_TEST_URL")
    if not base_url:
        pytest.fail("Start the isolated test stack with: sh tests/run_e2e.sh")
    with httpx.Client(base_url=base_url, timeout=3, trust_env=False) as client:
        yield client


def upload(client, filename, content=None):
    if content is None:
        content = (SAMPLES / filename).read_bytes()
    response = client.post("/imports", files={"file": (filename, content, "text/csv")})
    print(f"POST /imports ({filename}) -> {response.status_code} {response.text}")
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    assert str(UUID(job_id)) == job_id
    return job_id


def await_job(client, job_id, status, **expected_details):
    path = f"/imports/{job_id}"
    deadline = monotonic() + JOB_TIMEOUT_SECONDS
    payload = None
    while (remaining := deadline - monotonic()) > 0:
        response = client.get(path, timeout=min(remaining, 3))
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["job_id"] == job_id
        if payload["status"] in {"COMPLETED", "FAILED"}:
            print(f"GET {path} -> {response.status_code} {response.text}")
            assert payload == {"job_id": job_id, "status": status, **expected_details}
            return
        assert payload["status"] in {"PENDING", "PROCESSING"}, payload
        sleep(min(0.2, max(0, deadline - monotonic())))

    pytest.fail(f"{path} did not reach {status} in {JOB_TIMEOUT_SECONDS}s. Last response: {payload}")


def expect_summary(client, month, count, total, categories):
    response = client.get("/summary", params={"month": month})
    print(f"GET /summary?month={month} -> {response.status_code} {response.text}")
    assert response.status_code == 200, response.text
    summary = response.json()
    summary["categories"].sort(key=lambda row: row["category"])
    assert summary == {
        "month": month,
        "transaction_count": count,
        "total_huf": total,
        "categories": [
            {"category": category, "total_huf": amount} for category, amount in sorted(categories.items())
        ],
    }


def test_import_repeat_summary_and_correction(client):
    expect_summary(client, "2026-12", 0, 0, {})

    original = upload(client, "december.csv")
    await_job(client, original, "COMPLETED", result={"inserted_rows": 3, "skipped_rows": 0})
    repeated = upload(client, "december.csv")
    assert repeated != original
    await_job(client, repeated, "COMPLETED", result={"inserted_rows": 0, "skipped_rows": 3})

    november = upload(client, "november.csv")
    await_job(client, november, "COMPLETED", result={"inserted_rows": 1, "skipped_rows": 0})
    january = upload(
        client,
        "january.csv",
        b"transaction_id,date,category,amount_huf\nJAN-001,2027-01-01,egyeb,600\n",
    )
    await_job(client, january, "COMPLETED", result={"inserted_rows": 1, "skipped_rows": 0})
    expect_summary(client, "2026-11", 1, 900, {"utazás": 900})
    expect_summary(client, "2027-01", 1, 600, {"egyeb": 600})
    december_totals = {"étkezés": 2000, "utazás": 500}
    expect_summary(client, "2026-12", 3, 2500, december_totals)

    invalid = upload(client, "invalid.csv")
    await_job(
        client,
        invalid,
        "FAILED",
        error={"line": 3, "message": "Az összeg pozitív egész forint legyen a megengedett tartományban."},
    )
    expect_summary(client, "2026-12", 3, 2500, december_totals)

    corrected = upload(client, "corrected.csv")
    assert corrected != invalid
    await_job(client, corrected, "COMPLETED", result={"inserted_rows": 2, "skipped_rows": 0})
    expect_summary(client, "2026-12", 5, 3200, {"étkezés": 2300, "utazás": 900})
