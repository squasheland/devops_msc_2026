import logging
from time import sleep

import psycopg

from kiadasor import VERSION
from kiadasor.csv_input import InvalidCSV, parse_csv
from kiadasor.db import connect

LOGGER = logging.getLogger(__name__)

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
    try:
        rows = parse_csv(content)
    except InvalidCSV as error:
        connection.execute(
            "UPDATE jobs SET status = 'FAILED', error_line = %s, error_message = %s WHERE job_id = %s",
            (error.line, str(error), job_id),
        )
        LOGGER.info("job_id=%s status=FAILED line=%s", job_id, error.line)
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
    LOGGER.info("job_id=%s status=COMPLETED inserted_rows=%s skipped_rows=%s", job_id, inserted, skipped)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        with connect(autocommit=True) as connection:
            LOGGER.info("Worker version=%s database=connected", VERSION)
            # Keep ownership of recovery and processing for the lifetime of this session.
            connection.execute("SELECT pg_advisory_lock(840101)")
            recovered = connection.execute("UPDATE jobs SET status = 'PENDING' WHERE status = 'PROCESSING'")
            LOGGER.info("Worker recovered_jobs=%s", recovered.rowcount)

            while True:
                job = connection.execute(CLAIM_JOB).fetchone()
                if job is None:
                    sleep(0.5)
                    continue
                job_id, content = job
                LOGGER.info("job_id=%s status=PROCESSING", job_id)
                process_job(connection, job_id, content)
    except (OSError, psycopg.Error) as error:
        LOGGER.error("Worker database=error type=%s", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
