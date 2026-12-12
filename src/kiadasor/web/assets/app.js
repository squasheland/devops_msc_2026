const byId = (id) => document.getElementById(id);
const maxFileSize = 1024 * 1024;
const jobStorageKey = "kiadasor.latestImport";
const numberFormat = new Intl.NumberFormat("hu-HU");
const categoryColors = ["#3459cf", "#4c94bc", "#80b8b2", "#b7c8e8", "#8174bf", "#cc9052"];
const jobLabels = {
    PENDING: "Várakozik",
    PROCESSING: "Feldolgozás alatt",
    COMPLETED: "Sikeres import",
    FAILED: "Sikertelen import",
};

const upload = {
    form: byId("upload-form"),
    file: byId("csv-file"),
    name: byId("file-name"),
    zone: byId("drop-zone"),
    clear: byId("clear-file"),
    button: byId("upload-button"),
    error: byId("upload-error"),
};
const fileHint = upload.name.textContent;
const jobView = {
    meta: byId("job-meta"),
    id: byId("job-id"),
    status: byId("job-status"),
    message: byId("job-message"),
    error: byId("job-error"),
    errorLine: byId("job-error-line"),
    errorMessage: byId("job-error-message"),
    requestError: byId("job-request-error"),
    retry: byId("retry-job"),
};
const summary = {
    month: byId("summary-month"),
    previous: byId("previous-month"),
    next: byId("next-month"),
    total: byId("summary-total"),
    count: byId("summary-count"),
    feedback: byId("summary-feedback"),
    message: byId("summary-message"),
    categories: byId("category-list"),
    bar: byId("category-bar"),
    retry: byId("retry-summary"),
};

let selectedFile;
let uploading = false;
let selectedJob;
let jobRequest;
let summaryRequest;

function showMessage(element, message) {
    element.textContent = message;
    element.hidden = !message;
}

function preserveInteger(_key, value, context) {
    if (!Number.isInteger(value) || Number.isSafeInteger(value)) {
        return value;
    }
    if (!context?.source) {
        throw new Error("Ez a böngésző nem tudja pontosan megjeleníteni ezt az összeget.");
    }
    return BigInt(context.source);
}

async function requestJson(path, options = {}) {
    let response;
    try {
        response = await fetch(path, { cache: "no-store", ...options });
    } catch (error) {
        if (error.name === "AbortError") {
            throw error;
        }
        throw new Error("Az alkalmazás nem érhető el. Próbáld újra később.");
    }
    if (!response.ok) {
        const error = await response.json().catch(() => null);
        const detail = typeof error?.detail === "string" ? error.detail : `A kérés sikertelen (${response.status}).`;
        throw new Error(detail);
    }
    return JSON.parse(await response.text(), preserveInteger);
}

function amount(value) {
    return `${numberFormat.format(value)}\u00a0Ft`;
}

function renderCategories(categories) {
    const rows = document.createDocumentFragment();
    const segments = document.createDocumentFragment();
    categories.sort((a, b) => Number(BigInt(b.total_huf) - BigInt(a.total_huf)));

    for (const [index, category] of categories.entries()) {
        const color = categoryColors[index] ?? `hsl(${index * 137.5} 40% 56%)`;
        const segment = document.createElement("span");
        segment.style.backgroundColor = color;
        segment.style.flexGrow = String(category.total_huf);
        segments.append(segment);

        const row = document.createElement("tr");
        const name = document.createElement("th");
        name.scope = "row";
        name.style.setProperty("--category-color", color);
        name.textContent = category.category;
        row.append(name);
        row.insertCell().textContent = amount(category.total_huf);
        rows.append(row);
    }

    summary.categories.replaceChildren(rows);
    summary.bar.style.setProperty("--segment-gap", `${10 / categories.length}%`);
    summary.bar.replaceChildren(segments);
}

async function loadSummary() {
    summaryRequest?.abort();
    summaryRequest = new AbortController();
    const { signal } = summaryRequest;
    const month = summary.month.value;
    summary.previous.disabled = month === summary.month.min || !summary.month.validity.valid;
    summary.next.disabled = month === summary.month.max || !summary.month.validity.valid;

    summary.total.textContent = "—";
    showMessage(summary.count, "");
    summary.categories.replaceChildren();
    summary.bar.replaceChildren();
    summary.feedback.hidden = false;
    summary.retry.hidden = true;
    summary.message.removeAttribute("data-tone");

    if (!summary.month.validity.valid) {
        showMessage(summary.message, "Válassz hónapot ÉÉÉÉ-HH formátumban.");
        return;
    }

    showMessage(summary.message, "Kimutatás betöltése…");
    try {
        const result = await requestJson(`/summary?${new URLSearchParams({ month })}`, { signal });
        if (signal.aborted) {
            return;
        }
        const currency = document.createElement("span");
        currency.textContent = "Ft";
        summary.total.replaceChildren(numberFormat.format(result.total_huf), " ", currency);
        showMessage(summary.count, `${numberFormat.format(result.transaction_count)} tétel`);
        if (result.categories.length > 0) {
            renderCategories(result.categories);
            summary.feedback.hidden = true;
        } else {
            showMessage(summary.message, "Ebben a hónapban még nincs mentett tétel.");
        }
    } catch (error) {
        if (!signal.aborted) {
            summary.message.dataset.tone = "error";
            showMessage(summary.message, error.message);
            summary.retry.hidden = false;
        }
    }
}

function renderJob(job) {
    jobView.status.dataset.status = job.status;
    showMessage(jobView.status, jobLabels[job.status]);
    const result = job.result;
    showMessage(jobView.message, result ? `${numberFormat.format(result.inserted_rows)} új tétel, ${numberFormat.format(result.skipped_rows)} kihagyott sor.` : "");
    jobView.error.hidden = !job.error;
    if (job.error) {
        jobView.errorLine.textContent = `A fájl ${job.error.line}. sora`;
        jobView.errorMessage.textContent = job.error.message;
    }
}

async function trackJob(id) {
    jobRequest?.abort();
    jobRequest = new AbortController();
    const { signal } = jobRequest;
    const deadline = Date.now() + 60_000;
    selectedJob = id;

    jobView.id.textContent = id;
    jobView.meta.hidden = false;
    jobView.retry.hidden = true;
    showMessage(jobView.requestError, "");
    showMessage(jobView.status, "");
    jobView.error.hidden = true;
    showMessage(jobView.message, "Állapot lekérdezése…");

    try {
        let lastStatus;
        while (!signal.aborted && Date.now() < deadline) {
            const job = await requestJson(`/imports/${encodeURIComponent(id)}`, { signal });
            if (signal.aborted) {
                return;
            }
            if (job.status !== lastStatus) {
                renderJob(job);
                lastStatus = job.status;
            }
            if (job.status === "COMPLETED") {
                loadSummary();
                return;
            }
            if (job.status === "FAILED") {
                return;
            }
            await new Promise((resolve) => setTimeout(resolve, 750));
        }
        if (!signal.aborted) {
            showMessage(jobView.requestError, "Az import még nem ért véget. Az állapot később újra lekérdezhető.");
            jobView.retry.hidden = false;
        }
    } catch (error) {
        if (!signal.aborted) {
            showMessage(jobView.message, "");
            showMessage(jobView.requestError, error.message);
            jobView.retry.hidden = false;
        }
    }
}

function updateUploadControls() {
    upload.file.disabled = uploading;
    upload.clear.hidden = !selectedFile;
    upload.clear.disabled = uploading;
    upload.button.disabled = uploading || !selectedFile;
    upload.button.textContent = uploading ? "Feltöltés…" : "Importálás indítása";
    upload.name.textContent = selectedFile?.name ?? fileHint;
}

function selectFile(file) {
    showMessage(upload.error, "");
    if (file?.size > maxFileSize) {
        upload.file.value = "";
        selectedFile = undefined;
        showMessage(upload.error, "A CSV mérete legfeljebb 1 MiB lehet.");
    } else {
        selectedFile = file;
    }
    updateUploadControls();
}

upload.file.addEventListener("change", () => selectFile(upload.file.files[0]));
upload.clear.addEventListener("click", () => {
    upload.file.value = "";
    selectFile(undefined);
    upload.file.focus();
});
upload.zone.addEventListener("dragover", (event) => {
    event.preventDefault();
    upload.zone.toggleAttribute("data-dragging", !uploading);
});
upload.zone.addEventListener("dragleave", (event) => {
    if (!upload.zone.contains(event.relatedTarget)) {
        upload.zone.removeAttribute("data-dragging");
    }
});
upload.zone.addEventListener("drop", (event) => {
    event.preventDefault();
    upload.zone.removeAttribute("data-dragging");
    if (!uploading && event.dataTransfer.files[0]) {
        upload.file.value = "";
        selectFile(event.dataTransfer.files[0]);
    }
});

upload.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!selectedFile || uploading) {
        return;
    }
    uploading = true;
    updateUploadControls();
    showMessage(upload.error, "");
    const formData = new FormData();
    formData.append("file", selectedFile);
    try {
        const result = await requestJson("/imports", { method: "POST", body: formData });
        upload.file.value = "";
        selectedFile = undefined;
        trackJob(result.job_id);
        try {
            sessionStorage.setItem(jobStorageKey, result.job_id);
        } catch {
            // Tracking also works in the current page if browser storage is unavailable.
        }
    } catch (error) {
        showMessage(upload.error, error.message);
    } finally {
        uploading = false;
        updateUploadControls();
    }
});

function moveMonth(offset) {
    const [year, month] = summary.month.value.split("-").map(Number);
    const target = year * 12 + month - 1 + offset;
    const nextYear = String(Math.floor(target / 12)).padStart(4, "0");
    const nextMonth = String(target % 12 + 1).padStart(2, "0");
    summary.month.value = `${nextYear}-${nextMonth}`;
    loadSummary();
}

jobView.retry.addEventListener("click", () => trackJob(selectedJob));
summary.previous.addEventListener("click", () => moveMonth(-1));
summary.next.addEventListener("click", () => moveMonth(1));
summary.month.addEventListener("change", loadSummary);
summary.retry.addEventListener("click", loadSummary);

const today = new Date();
summary.month.value = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
loadSummary();

try {
    const previousJob = sessionStorage.getItem(jobStorageKey);
    if (previousJob) {
        trackJob(previousJob);
    }
} catch {
    // The page can start a new import if browser storage is unavailable.
}
