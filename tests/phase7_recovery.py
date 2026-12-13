#!/usr/bin/env python3
"""Rehearse Worker and PostgreSQL recovery on a running synthetic dev stack."""

import argparse
import fcntl
import json
import re
import shlex
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from uuid import UUID, uuid4

from phase1_smoke import DECEMBER, await_job, request
from phase6_slo import query

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "kiadasor"
QUEUE = (
    'kiadasor_jobs{status="PENDING"}'
    ' and ignoring(status) (kiadasor_jobs{status="PROCESSING"} == 0)'
    ' and ignoring(status) (kiadasor_jobs_collection_success == 1)'
)


def command(*args, stdin=None, stdout=subprocess.PIPE):
    print(f"$ {shlex.join(args)}", flush=True)
    result = subprocess.run(args, stdin=stdin, stdout=stdout, text=True, timeout=180, check=True)
    if stdout == subprocess.PIPE:
        return result.stdout.strip()


@contextmanager
def pause_dev(checkout, prefix):
    git_dir = Path(command("git", "-C", str(checkout), "rev-parse", "--absolute-git-dir"))
    pause_path = git_dir / f"kiadasor-{prefix}-dev.pause"
    # Wait for any in-progress reconciliation before marking this dev project paused.
    with pause_path.open("a") as pause:
        with (git_dir / "kiadasor-reconcile.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(pause, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            print(f"Dev GitOps szünetel: {prefix}-dev", flush=True)
            yield
        finally:
            fcntl.flock(pause, fcntl.LOCK_UN)
            print(f"Dev GitOps újra engedélyezve: {prefix}-dev", flush=True)


def service_url(compose, service, port):
    address = command(*compose, "port", service, str(port))
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", address):
        raise RuntimeError(f"A(z) {service} szolgáltatáshoz egy helyi port szükséges: {address!r}")
    return f"http://{address}"


def wait_for_pending(grafana, expected):
    datasource = f"{grafana}/api/datasources/proxy/uid/kiadasor-prometheus"
    deadline = monotonic() + 30
    while monotonic() < deadline:
        try:
            pending = query(datasource, QUEUE)
        except RuntimeError:
            pending = None
        if pending == expected:
            print(f"{timestamp()} Grafana: PENDING={expected}, PROCESSING=0", flush=True)
            return
        sleep(0.5)
    raise RuntimeError(f"A Grafana nem mutatott {expected} várakozó és 0 futó feladatot.")


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def summary(api):
    result = request(api, DECEMBER)
    assert result["month"] == "2026-12", result
    return result["transaction_count"], result["total_huf"]


def exercise_queue(compose, api, grafana):
    assert request(api, "/health")["status"] == "ok"
    original_count, original_total = summary(api)
    wait_for_pending(grafana, 0)
    if not command(*compose, "ps", "-q", "--status", "running", "worker"):
        raise RuntimeError("A próba előtt fusson a dev Worker.")

    files = [
        ("transaction_id,date,category,amount_huf\n"
         f"PHASE7-{uuid4().hex},2026-12-15,Helyreallitas-proba,100\n").encode()
        for _ in range(5)
    ]
    job_ids = []
    try:
        command(*compose, "stop", "worker")
        for index, content in enumerate(files, start=1):
            job = request(api, "/imports", data=content, expected=202, label=f"phase7-{index}.csv")
            job_ids.append(UUID(job["job_id"]))
        assert len(set(job_ids)) == len(files), job_ids
        assert request(api, "/health")["status"] == "ok"
        for job_id in job_ids:
            state = request(api, f"/imports/{job_id}")
            assert state["status"] == "PENDING", state
        assert summary(api) == (original_count, original_total)
        wait_for_pending(grafana, 5)
    finally:
        restarted_at = monotonic()
        command(*compose, "start", "worker")

    for job_id in job_ids:
        await_job(job_id, "COMPLETED", (1, 0), base=api)
    print(f"Öt COMPLETED feladat a Worker indításától: {monotonic() - restarted_at:.3f} s")
    wait_for_pending(grafana, 0)
    expected = original_count + 5, original_total + 500
    assert summary(api) == expected

    duplicate = request(api, "/imports", data=files[0], expected=202, label="phase7-1.csv ismétlés")
    await_job(UUID(duplicate["job_id"]), "COMPLETED", (0, 1), base=api)
    assert summary(api) == expected
    return job_ids, expected


def db_command(compose, program, *args, **kwargs):
    return command(*compose, "exec", "-T", "db", program, "-U", DATABASE, *args, **kwargs)


def snapshot(compose, database, job_ids):
    ids = ", ".join(f"'{job_id}'" for job_id in job_ids)
    sql = f"""
        WITH december AS (
            SELECT COUNT(*) AS count, COALESCE(SUM(amount_huf), 0) AS total
            FROM transactions
            WHERE occurred_on >= DATE '2026-12-01' AND occurred_on < DATE '2027-01-01'
        )
        SELECT json_build_object(
            'transaction_count', (SELECT COUNT(*) FROM transactions),
            'december_count', december.count,
            'december_total_huf', december.total,
            'active_jobs', (SELECT COUNT(*) FROM jobs WHERE status IN ('PENDING', 'PROCESSING')),
            'job_statuses', (SELECT json_object_agg(job_id, status) FROM jobs WHERE job_id IN ({ids}))
        ) FROM december
    """
    return json.loads(db_command(compose, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                                 "-d", database, "-c", " ".join(sql.split())))


def save_dump(compose, backup_dir):
    with NamedTemporaryFile(dir=backup_dir, prefix="phase7-", suffix=".dump", delete=False) as archive:
        path = Path(archive.name)
        try:
            print(f"{timestamp()} PostgreSQL-mentés kezdete", flush=True)
            db_command(compose, "pg_dump", "--format=custom", "-d", DATABASE, stdout=archive)
        except BaseException:
            path.unlink()
            raise
    print(f"Mentés a gazdagépen: {path.name} ({path.stat().st_size} bájt)")
    return path


def exercise_restore(compose, backup_dir, job_ids, expected):
    source = snapshot(compose, DATABASE, job_ids)
    print(f"Mentés előtti állapot: {json.dumps(source)}")
    assert (source["december_count"], source["december_total_huf"]) == expected, source
    assert source["active_jobs"] == 0, source
    assert source["job_statuses"] == {str(job_id): "COMPLETED" for job_id in job_ids}, source
    archive = save_dump(compose, backup_dir)

    target = f"phase7_restore_{uuid4().hex}"
    db_command(compose, "createdb", "--template=template0", target)
    try:
        with archive.open("rb") as dump:
            started = monotonic()
            db_command(compose, "pg_restore", "--single-transaction", "--exit-on-error",
                       "--no-owner", "--no-privileges", "-d", target, stdin=dump)
            print(f"pg_restore futási ideje: {monotonic() - started:.3f} s")
        restored = snapshot(compose, target, job_ids)
        print(f"Visszaállított állapot: {json.dumps(restored)}")
        assert restored == source, (restored, source)
        assert snapshot(compose, DATABASE, job_ids) == source
    finally:
        db_command(compose, "dropdb", target)
    print("A pg_dump pillanatképe után végzett módosítások ebből a mentésből nem állíthatók vissza.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="a próba dev projektjének külön telepítési klónja")
    parser.add_argument("--project-prefix", required=True, help="a dev próba egyedi Compose-projektelőtagja")
    parser.add_argument("--backup-dir", type=Path, default=Path.home() / ".local/share/kiadasor/backups")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.project_prefix):
        parser.error("érvénytelen Compose-projektelőtag")
    checkout = args.checkout.resolve()
    if checkout != Path(command("git", "-C", str(checkout), "rev-parse", "--show-toplevel")) or checkout == ROOT:
        parser.error("a külön telepítési klón gyökerét add meg")
    backup_dir = args.backup_dir.resolve()
    if backup_dir.is_relative_to(ROOT) or backup_dir.is_relative_to(checkout):
        parser.error("a mentési könyvtár a Git-klónokon kívül legyen")
    backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    compose = (
        "docker", "compose", "-p", f"{args.project_prefix}-dev",
        "--env-file", str(checkout / "deploy/dev.env"), "-f", str(checkout / "compose.yaml"),
        "-f", str(checkout / "deploy/compose.observability.yaml"),
    )
    print(f"{timestamp()} 7. fázis, elkülönített dev próba")
    print(f"Alapcommit: {command('git', '-C', str(ROOT), 'rev-parse', 'HEAD')}")
    with pause_dev(checkout, args.project_prefix):
        api = service_url(compose, "api", 8000)
        grafana = service_url(compose, "grafana", 3000)
        request(grafana, "/api/dashboards/uid/kiadasor-api", show=False)
        jobs, expected = exercise_queue(compose, api, grafana)
    exercise_restore(compose, backup_dir, jobs, expected)
    print(f"{timestamp()} A 7. fázis mindkét próbája sikeres.")


if __name__ == "__main__":
    main()
