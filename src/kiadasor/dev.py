"""Development entry point with browser reload for local frontend edits."""

from hashlib import sha256

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, PlainTextResponse

from kiadasor.api import WEB_ROOT, app as api

app = FastAPI(openapi_url=None)

RELOAD_SCRIPT = """<script data-revision="__REVISION__">
(() => {
    const revision = document.currentScript.dataset.revision;

    async function checkForChanges() {
        try {
            const response = await fetch("/__dev/frontend-revision", { cache: "no-store" });
            if (response.ok && (await response.text()) !== revision) {
                window.location.reload();
                return;
            }
        } catch {
            // The dev API may be restarting.
        }
        window.setTimeout(checkForChanges, 1000);
    }

    window.setTimeout(checkForChanges, 1000);
})();
</script>"""


def frontend_revision():
    digest = sha256()
    for path in sorted(WEB_ROOT.rglob("*")):
        if path.suffix not in {".html", ".css", ".js"} or not path.is_file():
            continue
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue  # Editors can briefly remove a file during an atomic save.
        digest.update(repr((path.relative_to(WEB_ROOT).as_posix(), stat.st_mtime_ns, stat.st_size)).encode())
    return digest.hexdigest()


@app.get("/", response_class=HTMLResponse)
def index():
    revision = frontend_revision()
    page = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    script = RELOAD_SCRIPT.replace("__REVISION__", revision)
    return HTMLResponse(page.replace("</body>", f"{script}\n</body>", 1), headers={"Cache-Control": "no-store"})


@app.get("/__dev/frontend-revision", response_class=PlainTextResponse)
def revision():
    return PlainTextResponse(frontend_revision(), headers={"Cache-Control": "no-store"})


app.mount("/", api)
