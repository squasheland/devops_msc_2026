BEGIN;

CREATE TABLE jobs (
    job_id uuid PRIMARY KEY,
    csv_content bytea NOT NULL CHECK (octet_length(csv_content) <= 1048576),
    status text NOT NULL DEFAULT 'PENDING',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    inserted_rows integer,
    skipped_rows integer,
    error_line integer,
    error_message text,
    CHECK (
        (status IN ('PENDING', 'PROCESSING')
            AND inserted_rows IS NULL AND skipped_rows IS NULL
            AND error_line IS NULL AND error_message IS NULL)
        OR (status = 'COMPLETED'
            AND inserted_rows IS NOT NULL AND inserted_rows >= 0
            AND skipped_rows IS NOT NULL AND skipped_rows >= 0
            AND error_line IS NULL AND error_message IS NULL)
        OR (status = 'FAILED'
            AND inserted_rows IS NULL AND skipped_rows IS NULL
            AND error_line IS NOT NULL AND error_line >= 1 AND error_message IS NOT NULL)
    )
);

CREATE INDEX pending_jobs ON jobs (created_at, job_id) WHERE status = 'PENDING';

CREATE TABLE transactions (
    transaction_id varchar(64) PRIMARY KEY,
    occurred_on date NOT NULL,
    category varchar(100) NOT NULL,
    amount_huf bigint NOT NULL CHECK (amount_huf > 0)
);

CREATE INDEX transactions_by_date ON transactions (occurred_on);

COMMIT;
