"""Verify one stage of a release promotion or rollback over HTTP."""

import argparse
from datetime import datetime

from phase1_smoke import DECEMBER, await_job, expect_summary, request, upload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="loopback API URL, for example http://127.0.0.1:8002")
    parser.add_argument("version", help="full commit ID of the expected release")
    parser.add_argument("--first-import", action="store_true", help="seed the empty December summary")
    options = parser.parse_args()
    base = options.base_url.rstrip("/")

    print(datetime.now().astimezone().isoformat(timespec="seconds"), flush=True)
    assert request(base, "/health") == {"status": "ok", "version": options.version}
    if options.first_import:
        expect_summary(base, DECEMBER, 0, 0, {})
        await_job(upload("december.csv", base=base), "COMPLETED", (3, 0), base=base)

    categories = {"étkezés": 2000, "utazás": 500}
    expect_summary(base, DECEMBER, 3, 2500, categories)
    await_job(upload("december.csv", base=base), "COMPLETED", (0, 3), base=base)
    expect_summary(base, DECEMBER, 3, 2500, categories)


if __name__ == "__main__":
    main()
