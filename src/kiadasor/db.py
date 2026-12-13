import os
from pathlib import Path

import psycopg


def connect(*, autocommit=False, options=None):
    password = Path(
        os.getenv("DB_PASSWORD_PATH", "/run/secrets/db_password")
    ).read_text(encoding="utf-8").rstrip("\r\n")
    return psycopg.connect(
        host=os.getenv("DB_HOST", "db"),
        dbname=os.getenv("DB_NAME", "kiadasor"),
        user=os.getenv("DB_USER", "kiadasor"),
        password=password,
        connect_timeout=3,
        autocommit=autocommit,
        options=options,
    )
