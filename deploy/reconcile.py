#!/usr/bin/env python3
"""Reconcile one detached deployment clone with origin/main."""

import argparse
import fcntl
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep
from urllib.request import urlopen

GHCR_DIGEST = re.compile(r"ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}")
# Both deployment releases hold this exclusive lock for the processing session.
# Query from inside the Worker container so its database client address can be matched.
WORKER_PROBE = """
from kiadasor import VERSION
from kiadasor.db import connect

with connect(autocommit=True) as connection:
    ready, = connection.execute('''
        SELECT EXISTS (
            SELECT 1
            FROM pg_locks AS locks
            JOIN pg_stat_activity AS activity USING (pid)
            WHERE locks.locktype = 'advisory'
              AND locks.mode = 'ExclusiveLock'
              AND locks.granted
              -- PostgreSQL stores the single bigint key in classid and objid.
              AND locks.classid = 0 AND locks.objid = 840101 AND locks.objsubid = 1
              AND activity.datname = current_database()
              AND activity.usename = current_user
              AND activity.client_addr = inet_client_addr()
        )
    ''').fetchone()
if ready:
    print(VERSION)
"""


def log(**fields):
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    print(timestamp, *(f"{name}={value}" for name, value in fields.items()), flush=True)


def run(*args, timeout=30, check=True):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        detail = " ".join((result.stderr or result.stdout).split())
        raise RuntimeError(f"{' '.join(args)} exited {result.returncode}: {detail}")
    return result


def dev_is_paused(path):
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def deploy(environment, project_prefix, commit):
    project = f"{project_prefix}-{environment}"
    compose = ("docker", "compose", "-f", "compose.yaml", "-p", project,
               "--env-file", f"deploy/{environment}.env")
    config = json.loads(run(*compose, "config", "--format", "json").stdout)
    api = config["services"]["api"]
    image = api["image"]
    if not GHCR_DIGEST.fullmatch(image) or config["services"]["worker"]["image"] != image:
        raise ValueError("the API and Worker must use the same GHCR digest")
    password_file = Path(config["secrets"]["db_password"]["file"])
    if not password_file.is_file() or not os.access(password_file, os.R_OK):
        raise ValueError(f"database password file is missing or unreadable: {password_file}")
    health_port, = (port for port in api["ports"] if port["target"] == 8000)
    if health_port.get("host_ip") != "127.0.0.1":
        raise ValueError("the API must publish port 8000 on loopback")
    health_url = f"http://127.0.0.1:{int(health_port['published'])}/health"

    log(commit=commit, environment=environment, project=project, image=image, status="deploying")
    run(*compose, "pull", "--policy", "missing", "api", timeout=120)
    release, = json.loads(run("docker", "image", "inspect", image).stdout)
    labels = release["Config"].get("Labels") or {}
    revision = labels.get("org.opencontainers.image.revision", "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("the image revision label must contain the release commit")
    run(*compose, "up", "-d", "--wait", "--no-build", "--wait-timeout", "60", timeout=150)

    api_id = run(*compose, "ps", "-q", "api").stdout.strip()
    worker_id = run(*compose, "ps", "-q", "worker").stdout.strip()
    containers = json.loads(run("docker", "inspect", api_id, worker_id).stdout)
    if any(container["Image"] != release["Id"] or container["State"]["Status"] != "running"
           for container in containers):
        raise ValueError("the API and Worker must be running the requested image")

    with urlopen(health_url, timeout=5) as response:
        health = json.load(response)
    if health != {"status": "ok", "version": revision}:
        raise ValueError(f"unexpected API health response: {health!r}")

    deadline = monotonic() + 10
    while monotonic() < deadline:
        worker, = json.loads(run("docker", "inspect", worker_id).stdout)
        if worker["State"]["Status"] != "running":
            raise ValueError("the Worker stopped before its startup could be verified")
        probe = run("docker", "exec", worker_id, "python", "-c", WORKER_PROBE,
                    timeout=5, check=False)
        if probe.returncode == 0 and (version := probe.stdout.strip()):
            if version != revision:
                raise ValueError(f"unexpected Worker version: {version}")
            log(commit=commit, environment=environment, project=project, image=image,
                api_version=health["version"], worker_version=version, health=health["status"])
            return
        sleep(0.5)
    raise ValueError("the Worker did not confirm ownership of the database processing lock")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="dedicated clone with a detached HEAD")
    parser.add_argument("environment", choices=("dev", "prod"), nargs="?")
    parser.add_argument("--project-prefix", default="kiadasor",
                        help="separate Compose projects for an isolated rehearsal")
    options = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", options.project_prefix):
        parser.error("invalid Compose project prefix")

    # Compose gives process variables precedence over --env-file.
    for key in ("APP_IMAGE", "API_PORT", "DB_PASSWORD_FILE"):
        os.environ.pop(key, None)
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    os.environ.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    commit = "unknown"
    try:
        checkout = options.checkout.resolve()
        os.chdir(checkout)
        if Path(run("git", "rev-parse", "--show-toplevel").stdout.strip()) != checkout:
            raise ValueError("checkout must be the root of the deployment clone")
        git_dir = Path(run("git", "rev-parse", "--absolute-git-dir").stdout.strip())
        with (git_dir / "kiadasor-reconcile.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log(environment=options.environment or "all", status="busy")
                return 0
            if run("git", "symbolic-ref", "-q", "HEAD", check=False).returncode != 1:
                raise ValueError("deployment clone must have a detached HEAD")
            if run("git", "status", "--porcelain").stdout:
                raise ValueError("deployment clone must have a clean working tree")
            run("git", "fetch", "--no-tags", "origin", "refs/heads/main", timeout=45)
            commit = run("git", "rev-parse", "FETCH_HEAD^{commit}").stdout.strip()
            if commit != run("git", "rev-parse", "HEAD").stdout.strip():
                run("git", "switch", "--detach", commit)

            dev_pause = git_dir / f"kiadasor-{options.project_prefix}-dev.pause"
            failed = False
            for environment in (options.environment,) if options.environment else ("dev", "prod"):
                if environment == "dev" and dev_is_paused(dev_pause):
                    log(commit=commit, environment="dev", project=f"{options.project_prefix}-dev", status="paused")
                    continue
                try:
                    deploy(environment, options.project_prefix, commit)
                except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
                    log(commit=commit, environment=environment, health="failed", error=str(error))
                    failed = True
            return int(failed)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        log(commit=commit, environment=options.environment or "all", health="failed", error=str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
