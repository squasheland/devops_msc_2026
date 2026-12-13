"""Run from the repository root with fresh, running dev and prod stacks."""

import json
import subprocess
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

DEV = "http://127.0.0.1:8001"
PROD = "http://127.0.0.1:8002"
DECEMBER = "/summary?month=2026-12"
NOVEMBER = "/summary?month=2026-11"
COMPOSE = ["docker", "compose"]
DEV_COMPOSE = COMPOSE + [
    "-f", "compose.yaml", "-f", "deploy/compose.dev.yaml",
    "-p", "kiadasor-dev", "--env-file", "deploy/dev.env",
]
PROD_COMPOSE = COMPOSE + ["-p", "kiadasor-prod", "--env-file", "deploy/prod.env"]


def command(args):
    print(f"$ {' '.join(args)}", flush=True)
    subprocess.run(args, check=True, timeout=180)


def request(base, path, *, data=None, expected=200, label=None, show=True):
    headers = {}
    if data is not None:
        boundary = uuid4().hex
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        data = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="sample.csv"\r\n'
            "Content-Type: text/csv\r\n\r\n"
        ).encode() + data + f"\r\n--{boundary}--\r\n".encode()

    try:
        response = urlopen(Request(base + path, data=data, headers=headers), timeout=5)
    except HTTPError as error:
        response = error
    with response:
        status = response.code
        payload = json.load(response)
    if show:
        method = "GET" if data is None else "POST"
        suffix = f" [{label}]" if label else ""
        print(f"{method} {base}{path}{suffix} -> {status} {json.dumps(payload, ensure_ascii=False)}")
    assert status == expected, (base, path, status, expected, payload)
    return payload


def upload(sample, *, base=DEV):
    data = (Path("samples") / sample).read_bytes()
    job = request(base, "/imports", data=data, expected=202, label=sample)["job_id"]
    return UUID(job)


def await_job(job, status, result=None, *, base=DEV):
    path = f"/imports/{job}"
    deadline = monotonic() + 15
    while monotonic() < deadline:
        payload = request(base, path, show=False)
        assert payload["job_id"] == str(job), payload
        if payload["status"] in {"COMPLETED", "FAILED"}:
            print(f"GET {base}{path} -> 200 {json.dumps(payload, ensure_ascii=False)}")
            assert payload["status"] == status, payload
            if result is not None:
                assert payload["result"] == dict(zip(("inserted_rows", "skipped_rows"), result)), payload
            return payload
        sleep(0.25)
    raise AssertionError(f"{job} nem érte el a(z) {status} állapotot 15 másodpercen belül")


def expect_summary(base, path, count, total, categories):
    summary = request(base, path)
    assert summary["month"] == path.split("=")[1], summary
    assert (summary["transaction_count"], summary["total_huf"]) == (count, total), summary
    assert {row["category"]: row["total_huf"] for row in summary["categories"]} == categories, summary


def main():
    print(datetime.now().astimezone().isoformat(timespec="seconds"))
    command(COMPOSE + ["version"])
    command(DEV_COMPOSE + ["ps"])
    command(PROD_COMPOSE + ["ps"])
    dev_health = request(DEV, "/health")
    assert dev_health == request(PROD, "/health")
    assert dev_health["status"] == "ok" and dev_health["version"]
    expect_summary(DEV, DECEMBER, 0, 0, {})
    expect_summary(PROD, DECEMBER, 0, 0, {})

    command(DEV_COMPOSE + ["stop", "worker"])
    job = upload("december.csv")
    path = f"/imports/{job}"
    assert request(DEV, path)["status"] == "PENDING"
    expect_summary(DEV, DECEMBER, 0, 0, {})

    # Simulate the persisted claim left by an interrupted worker.
    command(DEV_COMPOSE + [
        "exec", "-T", "db", "psql", "-v", "ON_ERROR_STOP=1", "-U", "kiadasor", "-d", "kiadasor",
        "-c", f"UPDATE jobs SET status = 'PROCESSING' WHERE job_id = '{job}' AND status = 'PENDING'",
    ])
    assert request(DEV, path)["status"] == "PROCESSING"
    command(DEV_COMPOSE + ["start", "worker"])
    await_job(job, "COMPLETED", (3, 0))
    command(DEV_COMPOSE + ["logs", "--tail=12", "worker"])

    command(DEV_COMPOSE + ["up", "-d", "--wait", "--force-recreate"])
    command(DEV_COMPOSE + ["ps"])
    command(PROD_COMPOSE + ["ps"])
    categories = {"étkezés": 2000, "utazás": 500}
    expect_summary(DEV, DECEMBER, 3, 2500, categories)
    expect_summary(PROD, DECEMBER, 0, 0, {})
    await_job(job, "COMPLETED", (3, 0))
    request(PROD, path, expected=404)

    await_job(upload("december.csv"), "COMPLETED", (0, 3))
    await_job(upload("november.csv"), "COMPLETED", (1, 0))
    expect_summary(DEV, NOVEMBER, 1, 900, {"utazás": 900})
    expect_summary(DEV, DECEMBER, 3, 2500, categories)

    failure = await_job(upload("invalid.csv"), "FAILED")
    assert failure["error"]["line"] == 3 and "pozitív egész" in failure["error"]["message"], failure
    expect_summary(DEV, DECEMBER, 3, 2500, categories)
    await_job(upload("corrected.csv"), "COMPLETED", (2, 0))
    expect_summary(DEV, DECEMBER, 5, 3200, {"étkezés": 2300, "utazás": 900})

    for size in (1024 * 1024 + 1, 2 * 1024 * 1024):
        request(DEV, "/imports", data=b"x" * size, label=f"{size} bytes", expected=413)
    request(DEV, "/summary?month=2026-13", expected=422)
    expect_summary(PROD, DECEMBER, 0, 0, {})
    print("Az első fázis ellenőrzése sikeres.")


if __name__ == "__main__":
    main()
