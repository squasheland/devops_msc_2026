from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST
from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

from kiadasor import MAX_CSV_BYTES, VERSION
from kiadasor.db import connect
from kiadasor.observability import HttpMetrics, log_event, metrics_payload

MAX_UPLOAD_REQUEST_BYTES = MAX_CSV_BYTES + 16 * 1024
UPLOAD_TOO_LARGE = "A CSV mérete legfeljebb 1 MiB lehet."
WEB_ROOT = Path(__file__).with_name("web")


class LimitImportBody:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/imports":
            await self.app(scope, receive, send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_UPLOAD_REQUEST_BYTES:
                scope["kiadasor.route_template"] = "/imports"
                response = JSONResponse({"detail": UPLOAD_TOO_LARGE}, status_code=413)
                await response(scope, receive, send)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        async def replay_body():
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": bytes(body), "more_body": False}
            body = None
            return message

        await self.app(scope, replay_body, send)


class AcceptedImport(BaseModel):
    job_id: UUID


class ImportResult(BaseModel):
    inserted_rows: int
    skipped_rows: int


class ImportErrorDetail(BaseModel):
    line: int
    message: str


class ImportStatus(BaseModel):
    job_id: UUID
    status: Literal["PENDING", "PROCESSING", "COMPLETED", "FAILED"]
    result: ImportResult | None = None
    error: ImportErrorDetail | None = None


class CategoryTotal(BaseModel):
    category: str
    total_huf: int


class MonthlySummary(BaseModel):
    month: str
    transaction_count: int
    total_huf: int
    categories: list[CategoryTotal]


app = FastAPI(title="Kiadásőr", version=VERSION)
app.add_middleware(LimitImportBody)
app.add_middleware(HttpMetrics, routes=app.router.routes)
app.mount("/assets", StaticFiles(directory=WEB_ROOT / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_ROOT / "index.html")


@app.post("/imports", status_code=202, responses={413: {"description": UPLOAD_TOO_LARGE}})
def create_import(file: Annotated[UploadFile, File(description="UTF-8 CSV, legfeljebb 1 MiB")]) -> AcceptedImport:
    content = file.file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(413, UPLOAD_TOO_LARGE)

    job_id = uuid4()
    with connect() as connection:
        connection.execute(
            "INSERT INTO jobs (job_id, csv_content) VALUES (%s, %s)", (job_id, content)
        )
    log_event("api", "job_transition", job_id=job_id, status="PENDING")
    return AcceptedImport(job_id=job_id)


@app.get("/imports/{job_id}", response_model_exclude_none=True)
def get_import(job_id: UUID) -> ImportStatus:
    with connect() as connection:
        row = connection.execute(
            """
            SELECT status, inserted_rows, skipped_rows, error_line, error_message
            FROM jobs WHERE job_id = %s
            """,
            (job_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(404, "A feladat nem található.")

    status, inserted_rows, skipped_rows, error_line, error_message = row
    result = ImportStatus(job_id=job_id, status=status)
    if status == "COMPLETED":
        result.result = ImportResult(inserted_rows=inserted_rows, skipped_rows=skipped_rows)
    if status == "FAILED":
        result.error = ImportErrorDetail(line=error_line, message=error_message)
    return result


@app.get("/summary")
def get_summary(month: Annotated[str, Query(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]) -> MonthlySummary:
    try:
        first_day = date.fromisoformat(f"{month}-01")
    except ValueError as error:
        raise HTTPException(422, "A hónap érvényes ÉÉÉÉ-HH alakú dátum legyen.") from error

    with connect() as connection:
        rows = connection.execute(
            """
            SELECT category, count(*), sum(amount_huf)
            FROM transactions
            WHERE occurred_on >= %s AND occurred_on < (%s::date + interval '1 month')::date
            GROUP BY category
            ORDER BY category
            """,
            (first_day, first_day),
        ).fetchall()

    return MonthlySummary(
        month=month,
        transaction_count=sum(count for _, count, _ in rows),
        total_huf=sum(int(total) for _, _, total in rows),
        categories=[CategoryTotal(category=category, total_huf=int(total)) for category, _, total in rows],
    )


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(await metrics_payload(), headers={"Content-Type": CONTENT_TYPE_LATEST})


@app.get("/health", responses={503: {"description": "Az adatbázis nem elérhető."}})
def health():
    try:
        with connect() as connection:
            connection.execute("SELECT 1").fetchone()
    except (OSError, psycopg.Error):
        return JSONResponse({"status": "unavailable", "version": VERSION}, status_code=503)
    return {"status": "ok", "version": VERSION}
