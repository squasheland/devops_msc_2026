#!/usr/bin/env python3
"""Measure the 10-minute SLO on a dedicated, already running Compose project."""

import argparse
import json
from datetime import datetime
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

WINDOW_SECONDS = 600
REQUEST_COUNT = 120
MIN_SUCCESS_RATIO = 0.99
COUNTER = "kiadasor_business_requests_total"
GOOD = COUNTER + '{outcome="non_5xx"}'
PROMQL = {
    "non_5xx": f"sum(increase({GOOD}[10m]))",
    "total": f"sum(increase({COUNTER}[10m]))",
    "resets": f"sum(resets({COUNTER}[10m]))",
}


def query(prometheus, expression):
    url = f"{prometheus}/api/v1/query?{urlencode({'query': expression})}"
    with urlopen(url, timeout=5) as response:
        payload = json.load(response)
    samples = payload["data"]["result"]
    if len(samples) != 1:
        raise RuntimeError(f"Várt egyetlen Prometheus-idősor: {expression}")
    return float(samples[0]["value"][1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    args = parser.parse_args()
    if query(args.prometheus, 'up{job="kiadasor-api"}') != 1:
        raise RuntimeError("A Prometheus még nem éri el az API metrikáit.")

    before = {name: query(args.prometheus, f"sum({metric})")
              for name, metric in (("non_5xx", GOOD), ("total", COUNTER))}
    started = monotonic()
    print(f"Kezdet {datetime.now().astimezone().isoformat(timespec='seconds')}", flush=True)
    successes = 0
    for index in range(REQUEST_COUNT):
        # Leave time for a baseline scrape and for a final scrape within the window.
        offset = 8 + 580 * index / (REQUEST_COUNT - 1)
        sleep(max(0, started + offset - monotonic()))
        try:
            with urlopen(f"{args.api}/summary?month=2026-12", timeout=5) as response:
                response.read()
                status = response.status
        except HTTPError as error:
            status = error.code
            error.close()
        successes += int(not 500 <= status < 600)
        if (index + 1) % 30 == 0:
            print(f"{index + 1} kérés, ebből {successes} 5xx nélküli", flush=True)

    sleep(max(0, started + WINDOW_SECONDS - monotonic()))
    print(f"Vége {datetime.now().astimezone().isoformat(timespec='seconds')}")
    measured = {name: query(args.prometheus, f"sum({metric})") - before[name]
                for name, metric in (("non_5xx", GOOD), ("total", COUNTER))}
    estimates = {name: query(args.prometheus, expr) for name, expr in PROMQL.items()}
    for name, expr in PROMQL.items():
        print(f"{expr} = {estimates[name]:.6f}")
    print(f"Pontos számlálókülönbség  {measured['non_5xx']:.0f} / {measured['total']:.0f}")
    if estimates["resets"] or measured != {"non_5xx": successes, "total": REQUEST_COUNT}:
        raise SystemExit("A számlálók nem egyeznek a próba forgalmával, vagy az API újraindult.")
    measured_ratio = measured["non_5xx"] / measured["total"]
    if estimates["total"] < 100:
        raise SystemExit("A Prometheus ablakában kevesebb mint 100 kérés látható.")
    prom_ratio = estimates["non_5xx"] / estimates["total"]
    passed = measured_ratio >= MIN_SUCCESS_RATIO and prom_ratio >= MIN_SUCCESS_RATIO
    print(f"SLI {measured_ratio:.2%}, PromQL {prom_ratio:.2%}, cél {MIN_SUCCESS_RATIO:.0%}")
    print("SLO teljesült." if passed else "SLO nem teljesült.")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
