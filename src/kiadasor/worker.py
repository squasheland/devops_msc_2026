import logging
from time import perf_counter, sleep

import psycopg

from kiadasor import VERSION
from kiadasor.csv_input import InvalidCSV, parse_csv
from kiadasor.db import connect
from kiadasor.observability import log_event

CLAIM_JOB = """
WITH next_job AS (
    SELECT job_id FROM jobs
    WHERE status = 'PENDING'
    ORDER BY created_at, job_id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
UPDATE jobs AS job SET status = 'PROCESSING'
FROM next_job
WHERE job.job_id = next_job.job_id
RETURNING job.job_id, job.csv_content
"""


def process_job(connection, job_id, content):
    started = perf_counter()
    try:
        try:
            rows = parse_csv(content)
        except InvalidCSV as error:
            connection.execute(
                "UPDATE jobs SET status = 'FAILED', error_line = %s, error_message = %s WHERE job_id = %s",
                (error.line, str(error), job_id),
            )
            log_event("worker", "job_transition", job_id=job_id, previous_status="PROCESSING",
                      status="FAILED", duration_seconds=round(perf_counter() - started, 6),
                      error_code="invalid_csv", error_line=error.line)
            return

        with connection.transaction(), connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO transactions (transaction_id, occurred_on, category, amount_huf)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (transaction_id) DO NOTHING
                """,
                rows,
            )
            inserted = cursor.rowcount
            skipped = len(rows) - inserted
            cursor.execute(
                """
                UPDATE jobs SET status = 'COMPLETED', inserted_rows = %s, skipped_rows = %s
                WHERE job_id = %s
                """,
                (inserted, skipped, job_id),
            )
    except (OSError, psycopg.Error):
        log_event("worker", "job_interrupted", level=logging.ERROR, job_id=job_id,
                  duration_seconds=round(perf_counter() - started, 6), error_code="database_error")
        raise

    log_event("worker", "job_transition", job_id=job_id, previous_status="PROCESSING",
              status="COMPLETED", duration_seconds=round(perf_counter() - started, 6),
              inserted_rows=inserted, skipped_rows=skipped)


def main():
    try:
        with connect(autocommit=True) as connection:
            log_event("worker", "started", version=VERSION, database="connected")
            # Keep ownership of recovery and processing for the lifetime of this session.
            connection.execute("SELECT pg_advisory_lock(840101)")
            recovered = connection.execute(
                "UPDATE jobs SET status = 'PENDING' WHERE status = 'PROCESSING' RETURNING job_id"
            ).fetchall()
            for job_id, in recovered:
                log_event("worker", "job_transition", job_id=job_id, previous_status="PROCESSING",
                          status="PENDING", reason="recovered_after_restart")

            while True:
                job = connection.execute(CLAIM_JOB).fetchone()
                if job is None:
                    sleep(0.5)
                    continue
                job_id, content = job
                log_event("worker", "job_transition", job_id=job_id, previous_status="PENDING",
                          status="PROCESSING")
                process_job(connection, job_id, content)
    except (OSError, psycopg.Error) as error:
        log_event("worker", "database_unavailable", level=logging.ERROR, error_code="database_error",
                  error_type=type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
