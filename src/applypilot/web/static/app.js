async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(formatApiError(err.detail || res.statusText));
  }
  return res.json();
}

function formatApiError(detail) {
  if (!detail) return "Request failed";
  if (typeof detail === "string") {
    if (detail === "Not Found") {
      return "Server endpoint missing — restart with: applypilot serve (after pip install -e \".[web]\")";
    }
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail.map((d) => d.msg || d.message || JSON.stringify(d)).join("; ");
  }
  return String(detail);
}

function applyResumeStatus(data) {
  const txtBadge = document.getElementById("resume-txt-badge");
  const pdfBadge = document.getElementById("resume-pdf-badge");
  const preview = document.getElementById("resume-preview");
  const downloads = document.getElementById("resume-downloads");
  const dlTxt = document.getElementById("dl-txt");
  const dlPdf = document.getElementById("dl-pdf");

  const hasTxt = Boolean(data.resume_txt);
  const hasPdf = Boolean(data.resume_pdf);
  const charCount = data.char_count || 0;

  txtBadge.textContent = hasTxt
    ? `resume.txt ✓ (${charCount.toLocaleString()} chars)`
    : "resume.txt — missing";
  txtBadge.className = "resume-badge " + (hasTxt ? "ok" : "missing");

  pdfBadge.textContent = hasPdf ? "resume.pdf ✓" : "resume.pdf — optional";
  pdfBadge.className = "resume-badge " + (hasPdf ? "ok" : "");

  if (data.preview) {
    preview.textContent = data.preview + (charCount > 500 ? "\n…" : "");
    preview.classList.remove("hidden");
  } else {
    preview.classList.add("hidden");
  }

  downloads.classList.toggle("hidden", !hasTxt && !hasPdf);
  dlTxt.classList.toggle("hidden", !hasTxt);
  dlPdf.classList.toggle("hidden", !hasPdf);
}

function scoreClass(score, reasoning) {
  if (score === 0 && reasoning && String(reasoning).includes("LLM error")) return "error";
  if (score == null) return "none";
  if (score >= 7) return "high";
  if (score >= 5) return "mid";
  return "low";
}

function scoreLabel(score, reasoning) {
  if (score === 0 && reasoning && String(reasoning).includes("LLM error")) return "!";
  return score != null ? score : "—";
}

function encodeJobPath(url) {
  return encodeURIComponent(url).replace(/%2F/g, "/");
}

async function loadSetup() {
  const setup = await api("/api/setup");
  const banner = document.getElementById("setup-banner");
  const issues = [];
  if (!setup.profile) issues.push("profile.json missing — run <code>applypilot init</code>");
  if (!setup.resume) issues.push("resume missing — upload below");
  if (!setup.llm_configured) issues.push("LLM API key not set (GEMINI_API_KEY in ~/.applypilot/.env)");
  if (!setup.searches) issues.push("searches.yaml missing — using defaults");

  if (issues.length) {
    banner.classList.remove("hidden");
    banner.innerHTML = "<strong>Setup needed:</strong> " + issues.join(" · ");
  } else {
    banner.classList.add("hidden");
  }
}

async function loadResume() {
  try {
    const data = await api("/api/resume");
    applyResumeStatus(data);
  } catch (err) {
    showResumeMessage(err.message, "error");
  }
}

function initResumeUpload() {
  const form = document.getElementById("resume-form");
  const input = document.getElementById("resume-file");
  const zone = document.getElementById("upload-zone");
  const filenameEl = document.getElementById("resume-filename");
  const uploadBtn = document.getElementById("resume-upload-btn");
  const messageEl = document.getElementById("resume-message");

  function setFile(file) {
    if (!file) return;
    const ext = file.name.split(".").pop()?.toLowerCase();
    if (!["txt", "pdf", "docx"].includes(ext)) {
      showResumeMessage("Use .txt, .pdf, or .docx", "error");
      return;
    }
    const dt = new DataTransfer();
    dt.items.add(file);
    input.files = dt.files;
    filenameEl.textContent = file.name;
    filenameEl.classList.remove("hidden");
    uploadBtn.disabled = false;
    messageEl.classList.add("hidden");
  }

  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setFile(e.dataTransfer.files[0]);
  });
  input.addEventListener("change", () => {
    if (input.files.length) setFile(input.files[0]);
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!input.files.length) return;

    uploadBtn.disabled = true;
    uploadBtn.textContent = "Uploading…";

    const body = new FormData();
    body.append("file", input.files[0]);

    try {
      const res = await fetch("/api/resume/upload", { method: "POST", body });
      let data;
      try {
        data = await res.json();
      } catch {
        throw new Error(res.status === 404
          ? "Server endpoint missing — restart: applypilot serve"
          : `Upload failed (${res.status})`);
      }
      if (!res.ok) throw new Error(formatApiError(data.detail));

      applyResumeStatus(data);
      const saved = data.saved.join(", ");
      if (data.warnings?.length) {
        showResumeMessage(`${saved} — ${data.warnings.join(" ")}`, "warn");
      } else {
        showResumeMessage(`Saved ${saved}`, "success");
      }
      input.value = "";
      filenameEl.classList.add("hidden");
      loadSetup();
    } catch (err) {
      showResumeMessage(err.message, "error");
    } finally {
      uploadBtn.disabled = !input.files?.length;
      uploadBtn.textContent = "Upload resume";
    }
  });
}

function showResumeMessage(text, type) {
  const el = document.getElementById("resume-message");
  el.textContent = text;
  el.className = `resume-message ${type}`;
  el.classList.remove("hidden");
}

const STAGES = ["discover", "enrich", "score", "tailor", "cover", "pdf"];

async function loadStats() {
  const s = await api("/api/stats");
  document.getElementById("stat-total").textContent = s.total;
  document.getElementById("stat-enriched").textContent = s.with_description;
  document.getElementById("stat-high-fit").textContent = s.high_fit ?? 0;
  document.getElementById("stat-ready").textContent = s.ready_to_apply;
  document.getElementById("stat-tailored").textContent = s.tailored;
  document.getElementById("stat-cover").textContent = s.with_cover_letter;

  const scoreBanner = document.getElementById("score-error-banner");
  if (s.score_errors > 0 && s.high_fit === 0) {
    scoreBanner.classList.remove("hidden");
    scoreBanner.innerHTML =
      `<strong>Scoring failed:</strong> ${s.score_errors} jobs scored 0 due to LLM API errors. ` +
      `Check your GEMINI_API_KEY in ~/.applypilot/.env and internet connection. ` +
      `Change filter to <em>All scores</em> to see jobs anyway.`;
  } else {
    scoreBanner.classList.add("hidden");
  }
  return s;
}

async function loadJobs() {
  const q = document.getElementById("search-q").value.trim();
  const minScore = document.getElementById("filter-score").value;
  const readyOnly = document.getElementById("filter-ready").checked;

  const params = new URLSearchParams({ limit: "100" });
  if (q) params.set("q", q);
  if (minScore) params.set("min_score", minScore);
  if (readyOnly) params.set("ready_only", "true");

  const data = await api(`/api/jobs?${params}`);
  const list = document.getElementById("jobs-list");
  const empty = document.getElementById("jobs-empty");
  const countEl = document.getElementById("jobs-count");
  list.innerHTML = "";

  const stats = await api("/api/stats");
  if (data.total === 0 && stats.total > 0) {
    empty.classList.remove("hidden");
    empty.textContent = minScore
      ? `No jobs with score ${minScore}+ (${stats.total} total — try "All scores")`
      : "No jobs match your search.";
    countEl.classList.add("hidden");
    return;
  }
  if (!data.jobs.length) {
    empty.classList.remove("hidden");
    empty.textContent = "No jobs yet. Run discover to find roles.";
    countEl.classList.add("hidden");
    return;
  }
  empty.classList.add("hidden");
  countEl.classList.remove("hidden");
  countEl.textContent = `Showing ${data.jobs.length} of ${data.total} jobs`;

  for (const job of data.jobs) {
    const card = document.createElement("article");
    card.className = "job-card";
    const score = job.fit_score;
    const reasoning = job.score_reasoning || "";
    const badges = [];
    if (job.tailored_resume_path) badges.push('<span class="badge ready">resume</span>');
    if (job.cover_letter_path) badges.push('<span class="badge ready">cover</span>');
    if (job.has_description) badges.push('<span class="badge">enriched</span>');
    if (score === 0 && reasoning.includes("LLM error")) {
      badges.push('<span class="badge error">score failed</span>');
    }

    card.innerHTML = `
      <div>
        <h3><a href="/jobs/${encodeJobPath(job.url)}">${escapeHtml(job.title || "Untitled")}</a></h3>
        <div class="meta">
          ${job.site ? `<span>${escapeHtml(job.site)}</span>` : ""}
          ${job.location ? `<span>${escapeHtml(job.location)}</span>` : ""}
          ${job.salary ? `<span>${escapeHtml(job.salary)}</span>` : ""}
        </div>
        ${badges.length ? `<div class="badges">${badges.join("")}</div>` : ""}
      </div>
      <div class="score-pill ${scoreClass(score, reasoning)}">${scoreLabel(score, reasoning)}</div>
    `;
    list.appendChild(card);
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let pollTimer = null;
let pipelineWasRunning = false;

function showPipelineRunning(plannedStages, message) {
  const box = document.getElementById("pipeline-status");
  const msg = document.getElementById("pipeline-message");
  box.classList.remove("hidden");
  msg.textContent = message || "Starting pipeline…";
  msg.style.color = "var(--accent)";
  renderStepper({
    planned_stages: plannedStages,
    completed_stages: [],
    current_stage: plannedStages[0] || null,
    running: true,
  });
  renderProgressBar({
    planned_stages: plannedStages,
    completed_stages: [],
    current_stage: plannedStages[0] || null,
    running: true,
  });
}

function renderStepper(status) {
  const stepper = document.getElementById("pipeline-stepper");
  const planned = status.planned_stages?.length ? status.planned_stages : STAGES;
  const done = new Set(status.completed_stages || []);
  if (!done.size && status.completed?.length) {
    for (const row of status.completed) {
      if (row.stage) done.add(row.stage);
    }
  }
  const current = status.current_stage;

  stepper.innerHTML = planned.map((name) => {
    let cls = "step-pill pending";
    if (done.has(name)) cls = "step-pill done";
    else if (name === current) cls = "step-pill active";
    const icon = done.has(name) ? "✓ " : name === current ? "● " : "";
    return `<span class="${cls}">${icon}${name}</span>`;
  }).join("");
}

function renderProgressBar(status) {
  const bar = document.getElementById("pipeline-progress-bar");
  const planned = status.planned_stages?.length ? status.planned_stages : STAGES;
  const completed = status.completed_stages || [];
  const doneCount = completed.length;
  const current = status.current_stage;
  let pct = planned.length ? (doneCount / planned.length) * 100 : 0;

  if (status.running && current === "score" && status.score_progress?.total) {
    const sp = status.score_progress;
    const stagePct = (sp.done / sp.total) * (100 / planned.length);
    pct = (doneCount / planned.length) * 100 + stagePct;
  } else if (status.running && current && !completed.includes(current)) {
    pct = Math.max(pct, ((doneCount + 0.15) / planned.length) * 100);
  }

  bar.style.width = `${Math.min(99, pct)}%`;
  if (!status.running && status.finished_at) bar.style.width = "100%";
}

async function pollPipeline() {
  const status = await api("/api/pipeline/status");
  const box = document.getElementById("pipeline-status");
  const msg = document.getElementById("pipeline-message");
  const detail = document.getElementById("pipeline-detail");
  const stages = document.getElementById("pipeline-stages");
  const btn = document.getElementById("run-btn");

  if (status.running || status.completed.length || status.error) {
    box.classList.remove("hidden");
  }

  renderStepper(status);
  renderProgressBar(status);

  if (status.running) {
    btn.disabled = true;
    const stage = status.current_stage || "";
    let label = stage ? `Running: ${stage}` : "Running…";
    if (status.score_progress?.total) {
      label += ` (${status.score_progress.done}/${status.score_progress.total})`;
    }
    msg.textContent = label;
    msg.style.color = "var(--accent)";
    if (status.detail) {
      detail.textContent = status.detail;
      detail.classList.remove("hidden");
    } else {
      detail.classList.add("hidden");
    }
    loadStats().catch(() => {});
    loadJobs().catch(() => {});
    pollTimer = setTimeout(pollPipeline, 1000);
  } else {
    btn.disabled = false;
    if (status.error) {
      msg.textContent = `Error: ${status.error}`;
      msg.style.color = "var(--danger)";
    } else if (status.finished_at) {
      msg.textContent = `Finished in ${status.elapsed.toFixed(1)}s`;
      msg.style.color = "var(--success)";
      loadStats();
      loadJobs();
    }
    if (pipelineWasRunning) {
      loadStats();
      loadJobs();
    }
  }

  pipelineWasRunning = Boolean(status.running);

  stages.innerHTML = "";
  for (const s of status.completed) {
    const li = document.createElement("li");
    li.textContent = `${s.stage}: ${s.status} (${s.elapsed?.toFixed?.(1) ?? "?"}s)`;
    stages.appendChild(li);
  }
}

document.getElementById("pipeline-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const stages = [...form.querySelectorAll('input[name="stages"]:checked')].map((el) => el.value);
  if (!stages.length) {
    alert("Select at least one stage");
    return;
  }

  const body = {
    stages,
    min_score: Number(form.min_score.value),
    workers: Number(form.workers.value),
    validation: form.validation.value,
    stream: form.stream.checked,
    skip_workday: form.skip_workday?.checked ?? true,
    skip_smartextract: form.skip_smartextract?.checked ?? false,
  };

  try {
    showPipelineRunning(stages, "Starting pipeline…");
    pipelineWasRunning = true;
    if (pollTimer) clearTimeout(pollTimer);
    pollPipeline();
    await api("/api/pipeline/run", { method: "POST", body: JSON.stringify(body) });
    pollPipeline();
  } catch (err) {
    const box = document.getElementById("pipeline-status");
    const msg = document.getElementById("pipeline-message");
    box.classList.remove("hidden");
    msg.textContent = err.message;
    msg.style.color = "var(--danger)";
  }
});

document.getElementById("refresh-jobs").addEventListener("click", loadJobs);
document.getElementById("search-q").addEventListener("input", debounce(loadJobs, 300));
document.getElementById("filter-score").addEventListener("change", loadJobs);
document.getElementById("filter-ready").addEventListener("change", loadJobs);

function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

loadSetup();
loadResume();
initResumeUpload();
loadStats();
loadJobs();
pollPipeline();
