// Upload PDFs -> follow the progress bar -> download the filled spreadsheet.
// Everything shown comes from the API and is inserted as text (never as HTML).
"use strict";

const STEPS = ["upload", "extracting", "building_case", "filling_spreadsheet"];
const POLL_MS = 1000;
// Share of the bar per phase: sending the files, the server checking them, then the extraction job.
const UPLOAD_END = 8;
const INGEST_END = 12;
const $ = (id) => document.getElementById(id);

const state = { files: [], extractionId: null, documents: {}, timer: null, clock: null, startedAt: 0, percent: 0 };

// ---------------------------------------------------------------- API
class ApiError extends Error {
  constructor(status, problem) {
    let message = (problem && problem.detail) || `Request failed (HTTP ${status})`;
    if (status === 401) message = "The API key is missing or wrong.";
    if (status === 0) message = "Could not reach the server.";
    if (problem && Array.isArray(problem.errors)) {
      message += "\n" + problem.errors
        .map((e) => e.filename ? `• ${e.filename}: ${e.message}` : `• ${e.message}`).join("\n");
    }
    super(message);
  }
}

const apiKey = () => $("api-key").value.trim();

async function api(path, { raw = false } = {}) {
  const response = await fetch(path, { headers: { "X-API-Key": apiKey() } });
  if (raw && response.ok) return response;
  const isJson = (response.headers.get("content-type") || "").includes("json");
  const data = isJson ? await response.json() : null;
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}

// fetch() cannot report upload progress; XMLHttpRequest can.
function uploadWithProgress(form, onProgress, onSent) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/v1/ingestions");
    xhr.setRequestHeader("X-API-Key", apiKey());
    xhr.responseType = "json";
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded, e.total); };
    xhr.upload.onload = onSent;
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300)
      ? resolve(xhr.response) : reject(new ApiError(xhr.status, xhr.response));
    xhr.onerror = () => reject(new ApiError(0, null));
    xhr.send(form);
  });
}

// ---------------------------------------------------------------- files
// Unit of a document that prints none. "" = as printed; a printed unit always wins on the server.
const UNITS = [["", "Unit: as printed"], ["rupees", "Rupees"], ["thousands", "Thousands ('000)"],
               ["lakhs", "Lakhs"], ["millions", "Millions"], ["crores", "Crores"]];

function addFiles(list) {
  for (const file of list) {
    const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
    const known = state.files.some((f) => f.file.name === file.name && f.file.size === file.size);
    if (isPdf && !known) state.files.push({ file, unit: "" });
  }
  renderFiles();
}

function unitSelect(entry) {
  const select = document.createElement("select");
  select.className = "unit";
  select.title = "Only needed when the document does not print its unit (e.g. a provisional sheet in lakhs)";
  for (const [value, label] of UNITS) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }
  select.value = entry.unit;
  select.onchange = () => { entry.unit = select.value; };
  return select;
}

function renderFiles() {
  $("file-list").replaceChildren(...state.files.map((entry, i) => {
    const li = document.createElement("li");
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = entry.file.name;
    const size = document.createElement("span");
    size.className = "size";
    size.textContent = mb(entry.file.size);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.title = "Remove";
    remove.textContent = "×";
    remove.onclick = () => { state.files.splice(i, 1); renderFiles(); };
    li.append(name, size, unitSelect(entry), remove);
    return li;
  }));
  $("start").disabled = state.files.length === 0;
}

const mb = (bytes) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;
const duration = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

// ---------------------------------------------------------------- progress display
function setProgress(percent, text, { busy = false, step = null } = {}) {
  state.percent = Math.max(state.percent, Math.min(100, Math.round(percent)));   // never moves backwards
  $("bar-fill").style.width = `${state.percent}%`;
  $("bar").setAttribute("aria-valuenow", String(state.percent));
  $("bar").classList.toggle("busy", busy);
  $("percent").textContent = `${state.percent}%`;
  $("status-text").textContent = text;
  if (step) markStep(step);
}

function setDetail(text) {
  state.detail = text;
  renderDetail();
}

function renderDetail() {
  const elapsed = `${duration((Date.now() - state.startedAt) / 1000)} elapsed`;
  $("status-detail").textContent = state.detail ? `${state.detail} · ${elapsed}` : elapsed;
}

function markStep(current, outcome = "active") {
  const index = STEPS.indexOf(current);
  document.querySelectorAll("#steps li").forEach((li, i) => {
    li.className = i < index ? "done" : i === index ? outcome : "";
  });
}

function finish() {
  stopTimers();
  setProgress(100, "Done: the spreadsheet is ready");
  document.querySelectorAll("#steps li").forEach((li) => { li.className = "done"; });
  $("bar").classList.add("done");
}

function fail(step, message) {
  stopTimers();
  $("bar").classList.remove("busy");
  $("bar").classList.add("failed");
  $("status-text").textContent = "Failed";
  markStep(step || "extracting", "failed");
  $("error").textContent = message;
  $("error").hidden = false;
  $("again-from-error").hidden = false;
}

function stopTimers() {
  clearTimeout(state.timer);
  clearInterval(state.clock);
}

// ---------------------------------------------------------------- flow
async function start() {
  if (state.keyRequired && !apiKey()) { $("api-key").focus(); return; }
  if (apiKey()) sessionStorage.setItem("apiKey", apiKey());

  $("upload-card").hidden = true;
  $("progress-card").hidden = false;
  $("error").hidden = true;
  $("again-from-error").hidden = true;
  $("bar").className = "bar";
  state.percent = 0;
  state.startedAt = Date.now();
  state.clock = setInterval(renderDetail, 1000);

  const n = state.files.length;
  const label = n === 1 ? state.files[0].file.name : `${n} documents`;
  setProgress(0, `Uploading ${label}`, { step: "upload" });

  const form = new FormData();
  state.files.forEach((entry) => { form.append("files", entry.file); form.append("units", entry.unit); });
  form.append("extract", "true");
  try {
    const ingestion = await uploadWithProgress(
      form,
      (sent, total) => {
        setProgress(UPLOAD_END * sent / total, `Uploading ${label}`);
        setDetail(`${mb(sent)} of ${mb(total)} sent`);
      },
      () => {
        setProgress(UPLOAD_END, "Checking the PDFs and preparing the page images", { busy: true });
        setDetail(`${n} document${n > 1 ? "s" : ""} received`);
      },
    );
    state.documents = Object.fromEntries(ingestion.documents.map((d) => [d.document_id, d]));
    const pages = ingestion.documents.reduce((sum, d) => sum + (d.total_pages || 0), 0);
    const before = ingestion.documents.filter((d) => d.duplicate).length;
    setProgress(INGEST_END, "Documents checked", { step: "extracting" });
    setDetail(`${ingestion.documents.length} document(s), ${pages} pages` + (before ? ` · ${before} uploaded before` : ""));
    state.extractionId = ingestion.extraction.extraction_id;
    show(ingestion.extraction);
  } catch (err) {
    fail("upload", err.message);
  }
}

// One extraction job snapshot -> bar, text and detail line.
function show(job) {
  if (job.status === "succeeded") { finish(); showResult(job); return; }
  if (job.status === "failed") { fail(job.stage, job.error ? job.error.message : "The job failed."); return; }

  const p = job.progress;
  const overall = INGEST_END + (100 - INGEST_END) * (p.percent || 0) / 100;
  const doc = state.documents[p.current_document];
  const name = doc ? doc.filename : "the document";
  const docNo = Math.min(p.documents_completed + 1, p.documents_total);

  if (job.status === "queued") {
    setProgress(overall, "Waiting for a free worker to start", { busy: true, step: "extracting" });
  } else if (job.stage === "extracting" && p.current_page) {
    setProgress(overall, `Reading page ${p.current_page} of ${p.current_document_pages} · ${name}`,
                { step: "extracting" });
    setDetail(`Document ${docNo} of ${p.documents_total} · ${p.pages_completed} of ${p.pages_total} pages read`);
  } else if (job.stage === "extracting") {
    setProgress(overall, `Preparing the pages of ${name} (straightening and choosing how to read each page)`,
                { busy: true, step: "extracting" });
    setDetail(`Document ${docNo} of ${p.documents_total}`);
  } else if (job.stage === "building_case") {
    setProgress(overall, "Combining the documents: choosing the best source for each fiscal year",
                { busy: true, step: "building_case" });
    setDetail(`${p.pages_total} pages read`);
  } else if (job.stage === "filling_spreadsheet") {
    setProgress(overall, "Filling the spreadsheet and checking its totals against the statements",
                { busy: true, step: "filling_spreadsheet" });
  }
  state.timer = setTimeout(poll, POLL_MS);
}

async function poll() {
  try {
    show(await api(`/v1/extractions/${state.extractionId}`));
  } catch (err) {
    fail("extracting", err.message);
  }
}

// ---------------------------------------------------------------- result
const BASIS = { audited: "Audited", provisional: "Provisional", unaudited: "Unaudited", projected: "Projected" };

function showResult(job) {
  const r = job.result;
  const sheet = r.spreadsheet;
  const checks = sheet.checks || {};
  const notFilled = sheet.years_not_filled || [];
  const toReview = (checks.mismatch || 0) + sheet.unmapped_lines + r.conflicts + notFilled.length;
  const rows = [
    ["Company", r.company_name || "Not stated"],
    ["Fiscal years", sheet.columns.map((c) => `FY ${c.fiscal_year} (${BASIS[c.basis] || c.basis})`).join(", ")],
    ...notFilled.map((y) => [`FY ${y.fiscal_year}`, `Not filled: ${y.reason}`]),
    ["Figures entered", String(sheet.cells_written)],
    ["Checks passed", `${checks.ok || 0} of ${Object.values(checks).reduce((a, b) => a + b, 0)}`],
    ["Status", toReview ? `${toReview} point(s) to review on the Review sheet` : "No open points"],
    ["Time taken", duration((Date.now() - state.startedAt) / 1000)],
  ];
  if (r.estimated_cost_usd != null) rows.push(["Model cost", `$${r.estimated_cost_usd.toFixed(4)}`]);

  $("summary").replaceChildren(...rows.flatMap(([label, value]) => {
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    if (label === "Status") {
      const badge = document.createElement("span");
      badge.className = `badge ${toReview ? "warn" : "ok"}`;
      badge.textContent = value;
      dd.append(badge);
    } else if (value.startsWith("Not filled: ")) {
      dd.className = "warn-text";
      dd.textContent = value;
    } else {
      dd.textContent = value;
    }
    return [dt, dd];
  }));
  $("result-card").hidden = false;
}

async function download() {
  const button = $("download");
  button.disabled = true;
  try {
    const response = await api(`/v1/extractions/${state.extractionId}/spreadsheet`, { raw: true });
    const match = /filename="?([^";]+)"?/.exec(response.headers.get("content-disposition") || "");
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = match ? match[1] : "spreadsheet.xlsx";
    a.click();
    URL.revokeObjectURL(url);
  } catch (err) {
    alert(err.message);
  } finally {
    button.disabled = false;
  }
}

function reset() {
  stopTimers();
  state.files = [];
  state.extractionId = null;
  state.detail = "";
  renderFiles();
  $("result-card").hidden = true;
  $("progress-card").hidden = true;
  $("upload-card").hidden = false;
}

// ---------------------------------------------------------------- wiring
// Local testing runs without authentication: then the key field is not needed.
async function detectAuth() {
  const response = await fetch("/v1/documents?limit=1");
  state.keyRequired = response.status === 401;
  $("api-key").closest("label").hidden = !state.keyRequired;
}

document.addEventListener("DOMContentLoaded", () => {
  state.keyRequired = true;
  detectAuth().catch(() => {});
  $("api-key").value = sessionStorage.getItem("apiKey") || "";
  $("file-input").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
  const zone = $("dropzone");
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); addFiles(e.dataTransfer.files); });
  $("start").addEventListener("click", start);
  $("download").addEventListener("click", download);
  $("again").addEventListener("click", reset);
  $("again-from-error").addEventListener("click", reset);
});
