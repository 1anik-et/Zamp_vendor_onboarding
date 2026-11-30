/* VeriFlow Frontend Controller — Live SSE Pipeline, Dashboard, Registry & AI Settings */

const STAGES_TEMPLATE = [
  { stage_number: 1, stage_key: "intake", stage_name: "Intake & Attachment Fingerprinting" },
  { stage_number: 2, stage_key: "extraction", stage_name: "Document Extraction & Vision OCR" },
  { stage_number: 3, stage_key: "rules", stage_name: "Compliance, Banking Checksums & Cross-Reference" },
  { stage_number: 4, stage_key: "risk_scoring", stage_name: "Risk Scoring & Policy Gatekeeping" },
  { stage_number: 5, stage_key: "ai_comms", stage_name: "Executive Reasoning & Vendor Outreach Draft" },
  { stage_number: 6, stage_key: "persistence", stage_name: "Audit Logging & ERP Provisioning" },
];

const state = {
  scenarios: [],
  activeScenarioId: null,
  scenarioFiles: [], // [{ filename, size_bytes, url }]
  uploadedFiles: [], // File[]
  inputMode: "form", // "form" | "json"
  activeStatusFilter: "",
  lastDecision: null,
  sessionApiKey: localStorage.getItem("veriflow_openai_key") || "",
  activeModel: localStorage.getItem("veriflow_openai_model") || "gpt-4o-mini",
  serverAiConfigured: false,
};

function esc(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function formatTime(iso) {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

// ── Navigation Tabs ──────────────────────────────────────────────────────────
function switchMainTab(tabName) {
  document.querySelectorAll(".nav-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tabName}`);
  });
  if (tabName === "dashboard") loadDashboard();
  if (tabName === "registry") loadRegistry();
}

function switchSubtab(name) {
  document.querySelectorAll(".subtab").forEach((b) => {
    b.classList.toggle("active", b.dataset.subtab === name);
  });
  document.querySelectorAll(".subtab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `subtab-${name}`);
  });
}

// ── AI Config & Health ───────────────────────────────────────────────────────
async function refreshAiStatus() {
  try {
    const res = await fetch("/api/config");
    const data = await res.json();
    state.serverAiConfigured = Boolean(data.ai_configured);
    if (data.model && !localStorage.getItem("veriflow_openai_model")) {
      state.activeModel = data.model;
    }
    const pill = document.getElementById("btn-ai-settings");
    const label = document.getElementById("ai-pill-label");
    const hasEffectiveKey = state.serverAiConfigured || Boolean(state.sessionApiKey.trim());
    if (hasEffectiveKey) {
      pill.className = "ai-pill ai-pill-live";
      label.textContent = `OpenAI Live (${state.activeModel})`;
    } else {
      pill.className = "ai-pill ai-pill-warn";
      label.textContent = "Rules-Only · Add OpenAI Key";
    }
  } catch (err) {
    console.error("Failed to fetch AI config:", err);
  }
}

function openAiModal() {
  document.getElementById("modal-openai-key").value = state.sessionApiKey;
  document.getElementById("modal-openai-model").value = state.activeModel;
  document.getElementById("modal-test-result").classList.add("hidden");
  document.getElementById("ai-modal-backdrop").classList.remove("hidden");
}

function closeAiModal() {
  document.getElementById("ai-modal-backdrop").classList.add("hidden");
}

async function saveAiSettings() {
  const key = document.getElementById("modal-openai-key").value.trim();
  const model = document.getElementById("modal-openai-model").value;
  const persistEnv = document.getElementById("modal-persist-env").checked;

  state.sessionApiKey = key;
  state.activeModel = model;
  if (key) localStorage.setItem("veriflow_openai_key", key);
  else localStorage.removeItem("veriflow_openai_key");
  localStorage.setItem("veriflow_openai_model", model);

  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      openai_api_key: key || null,
      model,
      persist_to_env: persistEnv,
    }),
  });
  await refreshAiStatus();
  closeAiModal();
}

async function testAiConnection() {
  const box = document.getElementById("modal-test-result");
  const key = document.getElementById("modal-openai-key").value.trim();
  const model = document.getElementById("modal-openai-model").value;
  box.classList.remove("hidden");
  box.textContent = `Testing OpenAI (${model})...`;

  await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ model }),
  });

  const headers = key ? { "X-OpenAI-API-Key": key } : {};
  const res = await fetch("/api/config/test", { method: "POST", headers });
  const data = await res.json();
  if (data.ok) {
    box.style.background = "var(--green-soft)";
    box.style.borderColor = "var(--green-border)";
    box.style.color = "var(--green)";
    box.textContent = `Connected to ${data.model} (response: "${data.reply}")`;
  } else {
    box.style.background = "var(--red-soft)";
    box.style.borderColor = "var(--red-border)";
    box.style.color = "var(--red)";
    box.textContent = `Connection check failed: ${data.error}`;
  }
}

// ── Scenarios & Form Synchronization ─────────────────────────────────────────
async function loadScenarios() {
  const res = await fetch("/api/scenarios");
  state.scenarios = await res.json();
  const container = document.getElementById("scenario-pills");
  container.innerHTML = "";
  state.scenarios.forEach((sc, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "scenario-pill";
    btn.dataset.scenarioId = sc.scenario_id;
    const expCls = `pill-${sc.expected_status}`;
    btn.innerHTML = `
      <div class="scenario-pill-top">
        <span class="scenario-badge">${esc(sc.badge)}</span>
        <span class="pill ${expCls}">${esc(sc.expected_status)}</span>
      </div>
      <div class="scenario-pill-title">${esc(sc.title)}</div>
    `;
    btn.addEventListener("click", () => selectScenario(sc.scenario_id));
    container.appendChild(btn);
    if (idx === 0) selectScenario(sc.scenario_id);
  });
}

function selectScenario(scenarioId) {
  const sc = state.scenarios.find((s) => s.scenario_id === scenarioId);
  if (!sc) return;

  state.activeScenarioId = sc.scenario_id;
  state.scenarioFiles = [...(sc.file_details || [])];
  state.uploadedFiles = [];

  document.querySelectorAll(".scenario-pill").forEach((el) => {
    el.classList.toggle("active", el.dataset.scenarioId === scenarioId);
  });
  const descEl = document.getElementById("scenario-description");
  descEl.textContent = sc.description;
  descEl.classList.remove("hidden");

  populateForm(sc.submission);
  renderAttachments();
  resetStageUI();
  document.getElementById("decision-panel").classList.add("hidden");
}

function populateForm(sub) {
  const form = document.getElementById("onboarding-form");
  const fields = [
    "vendor_name",
    "legal_entity_name",
    "dba_name",
    "entity_type",
    "country",
    "tax_id",
    "contact_name",
    "contact_email",
    "website",
    "annual_contract_value_usd",
    "bank_account_holder",
    "bank_name",
    "bank_country",
    "payment_currency",
    "account_number_or_iban",
    "routing_or_swift",
  ];
  fields.forEach((name) => {
    const input = form.elements[name];
    if (input) input.value = sub[name] ?? "";
  });
  document.getElementById("raw-json-input").value = JSON.stringify(sub, null, 2);
}

function readSubmissionFromForm() {
  if (state.inputMode === "json") {
    return JSON.parse(document.getElementById("raw-json-input").value);
  }
  const form = document.getElementById("onboarding-form");
  const val = (k) => (form.elements[k] ? form.elements[k].value.trim() : "");
  const payload = {
    vendor_name: val("vendor_name"),
    legal_entity_name: val("legal_entity_name"),
    dba_name: val("dba_name") || null,
    country: val("country").toUpperCase(),
    tax_id: val("tax_id"),
    entity_type: val("entity_type") || "Corporation",
    website: val("website") || null,
    contact_name: val("contact_name"),
    contact_email: val("contact_email"),
    annual_contract_value_usd: Number(val("annual_contract_value_usd") || 0),
    payment_currency: val("payment_currency").toUpperCase() || "USD",
    bank_account_holder: val("bank_account_holder"),
    bank_name: val("bank_name"),
    bank_country: val("bank_country").toUpperCase() || null,
    account_number_or_iban: val("account_number_or_iban"),
    routing_or_swift: val("routing_or_swift"),
    scenario_tag: state.activeScenarioId,
  };
  return payload;
}

function setInputMode(mode) {
  if (mode === state.inputMode) return;
  if (mode === "json") {
    const payload = readSubmissionFromForm();
    document.getElementById("raw-json-input").value = JSON.stringify(payload, null, 2);
    document.getElementById("form-fields-view").classList.add("hidden");
    document.getElementById("json-fields-view").classList.remove("hidden");
  } else {
    try {
      const parsed = JSON.parse(document.getElementById("raw-json-input").value);
      populateForm(parsed);
    } catch {
      alert("Invalid JSON syntax — fix JSON before switching back to Form View.");
      return;
    }
    document.getElementById("json-fields-view").classList.add("hidden");
    document.getElementById("form-fields-view").classList.remove("hidden");
  }
  state.inputMode = mode;
  document.getElementById("mode-form-btn").classList.toggle("active", mode === "form");
  document.getElementById("mode-json-btn").classList.toggle("active", mode === "json");
}

function resetBlankForm() {
  state.activeScenarioId = null;
  state.scenarioFiles = [];
  state.uploadedFiles = [];
  document.querySelectorAll(".scenario-pill").forEach((el) => el.classList.remove("active"));
  document.getElementById("scenario-description").classList.add("hidden");
  populateForm({
    vendor_name: "",
    legal_entity_name: "",
    dba_name: "",
    entity_type: "Corporation",
    country: "US",
    tax_id: "",
    contact_name: "",
    contact_email: "",
    website: "",
    annual_contract_value_usd: 50000,
    bank_account_holder: "",
    bank_name: "",
    bank_country: "US",
    payment_currency: "USD",
    account_number_or_iban: "",
    routing_or_swift: "",
  });
  renderAttachments();
  resetStageUI();
  document.getElementById("decision-panel").classList.add("hidden");
}

function renderAttachments() {
  const list = document.getElementById("attached-files-list");
  list.innerHTML = "";

  state.scenarioFiles.forEach((f, idx) => {
    const ext = (f.filename.split(".").pop() || "FILE").toUpperCase();
    const row = document.createElement("div");
    row.className = "file-chip";
    row.innerHTML = `
      <div class="file-chip-left">
        <span class="file-ext">${esc(ext)}</span>
        <a class="file-name-link" href="${esc(f.url)}" target="_blank" rel="noopener" title="Open sample file">${esc(f.filename)}</a>
        <span class="muted small">(${formatBytes(f.size_bytes)} · Scenario Bundle)</span>
      </div>
      <button type="button" class="file-remove-btn" title="Remove file">&times;</button>
    `;
    row.querySelector(".file-remove-btn").addEventListener("click", () => {
      state.scenarioFiles.splice(idx, 1);
      renderAttachments();
    });
    list.appendChild(row);
  });

  state.uploadedFiles.forEach((f, idx) => {
    const ext = (f.name.split(".").pop() || "FILE").toUpperCase();
    const row = document.createElement("div");
    row.className = "file-chip";
    row.innerHTML = `
      <div class="file-chip-left">
        <span class="file-ext">${esc(ext)}</span>
        <span class="file-name-link">${esc(f.name)}</span>
        <span class="muted small">(${formatBytes(f.size)} · Local Upload)</span>
      </div>
      <button type="button" class="file-remove-btn" title="Remove file">&times;</button>
    `;
    row.querySelector(".file-remove-btn").addEventListener("click", () => {
      state.uploadedFiles.splice(idx, 1);
      renderAttachments();
    });
    list.appendChild(row);
  });
}

// ── Live Pipeline Stage Rendering & SSE Runner ───────────────────────────────
function resetStageUI() {
  const list = document.getElementById("stages-list");
  list.innerHTML = "";
  document.getElementById("run-id-badge").classList.add("hidden");
  document.getElementById("pipeline-subtitle").textContent =
    "Ready to ingest submission and stream stage-by-stage verification.";
  STAGES_TEMPLATE.forEach((st) => {
    const item = document.createElement("div");
    item.className = "stage-item";
    item.id = `stage-${st.stage_key}`;
    item.innerHTML = `
      <div class="stage-num">${st.stage_number}</div>
      <div class="stage-body">
        <div class="stage-top">
          <div class="stage-title">${esc(st.stage_name)}</div>
          <div class="stage-time">Waiting</div>
        </div>
        <div class="stage-summary">Queued for execution</div>
      </div>
    `;
    list.appendChild(item);
  });
}

function updateStageCard(evt) {
  const item = document.getElementById(`stage-${evt.stage_key}`);
  if (!item) return;
  item.className = `stage-item ${evt.status}`;
  const numEl = item.querySelector(".stage-num");
  if (evt.status === "completed") numEl.textContent = "✓";
  else if (evt.status === "warning") numEl.textContent = "!";
  else if (evt.status === "failed") numEl.textContent = "✕";
  else numEl.textContent = String(evt.stage_number);

  item.querySelector(".stage-time").textContent =
    evt.status === "running" ? "Running..." : `${evt.duration_ms} ms`;
  item.querySelector(".stage-summary").textContent = evt.summary;

  if (evt.details && evt.details.run_id) {
    const badge = document.getElementById("run-id-badge");
    badge.textContent = evt.details.run_id;
    badge.classList.remove("hidden");
  }
}

async function runLivePipeline(event) {
  event.preventDefault();
  let submission;
  try {
    submission = readSubmissionFromForm();
  } catch (err) {
    alert(`Invalid submission JSON: ${err.message}`);
    return;
  }

  const runBtn = document.getElementById("btn-run-pipeline");
  runBtn.disabled = true;
  runBtn.textContent = "Executing Pipeline Live...";
  document.getElementById("decision-panel").classList.add("hidden");
  resetStageUI();
  document.getElementById("pipeline-subtitle").textContent =
    `Streaming live execution for ${submission.legal_entity_name || submission.vendor_name}...`;

  const fd = new FormData();
  fd.append("submission_json", JSON.stringify(submission));
  if (state.activeScenarioId) {
    fd.append("scenario_id", state.activeScenarioId);
    fd.append(
      "keep_scenario_files",
      JSON.stringify(state.scenarioFiles.map((f) => f.filename))
    );
  }
  fd.append("model", state.activeModel);
  state.uploadedFiles.forEach((f) => fd.append("files", f, f.name));

  const headers = {};
  if (state.sessionApiKey.trim()) {
    headers["X-OpenAI-API-Key"] = state.sessionApiKey.trim();
  }

  try {
    const response = await fetch("/api/onboard/stream", {
      method: "POST",
      headers,
      body: fd,
    });
    if (!response.ok) {
      const errBody = await response.text();
      throw new Error(errBody || `HTTP ${response.status}`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");

      let sepIndex;
      while ((sepIndex = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, sepIndex).trim();
        buffer = buffer.slice(sepIndex + 2);
        if (!frame) continue;

        let evtType = "message";
        const dataLines = [];
        frame.split("\n").forEach((line) => {
          if (line.startsWith("event:")) evtType = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
        });

        if (dataLines.length) {
          const payload = JSON.parse(dataLines.join("\n"));
          if (evtType === "stage") {
            updateStageCard(payload);
          } else if (evtType === "decision") {
            renderDecision(payload);
            refreshDashboardCount();
          }
        }
      }
    }
  } catch (err) {
    document.getElementById("pipeline-subtitle").textContent = `Execution failed: ${err.message}`;
    alert(`Pipeline error: ${err.message}`);
  } finally {
    runBtn.disabled = false;
    runBtn.textContent = "Run Live Verification Pipeline";
  }
}

// ── Decision Output Rendering ────────────────────────────────────────────────
function renderDecision(d) {
  state.lastDecision = d;
  const panel = document.getElementById("decision-panel");
  panel.classList.remove("hidden");

  const banner = document.getElementById("decision-banner");
  banner.className = `decision-banner ${d.status}`;

  document.getElementById("decision-status-stamp").textContent = d.status;
  document.getElementById("decision-headline").textContent = d.decision_headline;
  document.getElementById("decision-meta").textContent =
    `${d.run_id} · ${d.total_duration_ms} ms · Mode: ${d.ai_mode === "openai_live" ? "OpenAI " + d.ai_model : "Deterministic Rules"}`;
  document.getElementById("decision-risk-score").textContent = String(d.risk_score);
  document.getElementById("decision-risk-tier").textContent = `${d.risk_tier} RISK`;
  document.getElementById("decision-reasoning").textContent = d.executive_reasoning;
  document.getElementById("pipeline-subtitle").textContent =
    `Completed ${d.stages.length} stages in ${d.total_duration_ms} ms -> ${d.status}`;

  const badge = document.getElementById("run-id-badge");
  badge.textContent = d.run_id;
  badge.classList.remove("hidden");

  // 1. Rules Tab
  const failCount = d.rule_checks.filter((r) => r.status === "FAIL").length;
  const warnCount = d.rule_checks.filter((r) => r.status === "WARN").length;
  document.getElementById("subtab-rules-count").textContent =
    `(${d.rule_checks.length}${failCount ? ` · ${failCount} Fail` : warnCount ? ` · ${warnCount} Warn` : ""})`;

  const rulesSorted = [...d.rule_checks].sort((a, b) => {
    const rank = { FAIL: 0, WARN: 1, PASS: 2 };
    return (rank[a.status] ?? 3) - (rank[b.status] ?? 3);
  });

  document.getElementById("subtab-rules").innerHTML = `<div class="rule-list">${rulesSorted
    .map(
      (r) => `
      <div class="rule-item ${esc(r.status)}">
        <div class="rule-top">
          <div class="rule-title"><code>${esc(r.rule_id)}</code> · ${esc(r.rule_name)}</div>
          <div>
            <span class="pill pill-${esc(r.status)}">${esc(r.status)}</span>
            <span class="muted small" style="margin-left:6px;">${esc(r.severity.toUpperCase())}</span>
          </div>
        </div>
        <div><strong>${esc(r.summary)}</strong></div>
        <div class="rule-evidence">${esc(r.evidence)}</div>
        ${r.recommended_action ? `<div class="rule-action">Action: ${esc(r.recommended_action)}</div>` : ""}
      </div>`
    )
    .join("")}</div>`;

  // 2. Extracted Documents Tab
  document.getElementById("subtab-docs-count").textContent = `(${d.extracted_documents.length})`;
  if (!d.extracted_documents.length) {
    document.getElementById("subtab-docs").innerHTML =
      `<p class="muted">No supporting documents were attached to this submission.</p>`;
  } else {
    document.getElementById("subtab-docs").innerHTML = d.extracted_documents
      .map(
        (doc) => `
        <div class="doc-card">
          <div class="rule-top">
            <div>
              <strong>${esc(doc.filename)}</strong>
              <span class="muted small"> · ${formatBytes(doc.file_size_bytes)} · ${esc(doc.ingestion_method)} ${doc.used_llm ? "· OpenAI Extracted" : "· pypdf Parse"}</span>
            </div>
            <span class="pill ${doc.detected_doc_type === "invoice_misfiled" || doc.detected_doc_type === "unknown" ? "pill-FAIL" : "pill-PASS"}">
              ${esc(doc.detected_doc_type)}
            </span>
          </div>
          <div class="small muted" style="margin-top:4px;">${esc(doc.extraction_notes)}</div>
          <div class="doc-kv-grid">
            <div class="doc-kv"><span>Extracted Legal Name</span><strong>${esc(doc.extracted_legal_name || "—")}</strong></div>
            <div class="doc-kv"><span>Extracted Tax ID</span><strong>${esc(doc.extracted_tax_id || "—")}</strong></div>
            <div class="doc-kv"><span>Account Holder</span><strong>${esc(doc.extracted_account_holder || "—")}</strong></div>
            <div class="doc-kv"><span>IBAN / Account</span><strong>${esc(doc.extracted_iban_or_account || "—")}</strong></div>
            <div class="doc-kv"><span>Bank Country</span><strong>${esc(doc.extracted_bank_country || "—")}</strong></div>
            <div class="doc-kv"><span>Expiry Date</span><strong>${esc(doc.extracted_expiry_date || "—")}</strong></div>
          </div>
          ${doc.raw_text_snippet ? `<pre class="code-block">${esc(doc.raw_text_snippet)}</pre>` : ""}
        </div>`
      )
      .join("");
  }

  // 3. Vendor Notice & ERP Tab
  const c = d.communication;
  const erpHtml = d.erp_provisioning_payload
    ? `<div style="margin-top:14px;">
         <div class="section-label">ERP / AP Auto-Provisioning Payload</div>
         <pre class="code-block">${esc(JSON.stringify(d.erp_provisioning_payload, null, 2))}</pre>
       </div>`
    : "";
  const escHtml = c.internal_escalation_note
    ? `<div class="escalation-alert">
         <strong>Internal Procurement / Compliance Note:</strong><br/>
         ${esc(c.internal_escalation_note)}
       </div>`
    : "";
  const actionsHtml = c.action_items?.length
    ? `<div style="margin-bottom:12px;">
         <div class="section-label">Required Vendor Action Items</div>
         <ul style="margin:4px 0 0 18px;font-size:13px;">
           ${c.action_items.map((a) => `<li>${esc(a)}</li>`).join("")}
         </ul>
       </div>`
    : "";

  document.getElementById("subtab-comms").innerHTML = `
    ${actionsHtml}
    <div class="email-preview">
      <div class="email-head">
        <div>
          <div><strong>To:</strong> ${esc(c.recipient_name)} &lt;${esc(c.recipient_email)}&gt;</div>
          <div><strong>Subject:</strong> ${esc(c.subject)}</div>
        </div>
        <button type="button" id="btn-copy-email" class="btn-ghost btn-sm">Copy Email</button>
      </div>
      <div class="email-body">${esc(c.body)}</div>
    </div>
    ${escHtml}
    ${erpHtml}
  `;

  document.getElementById("btn-copy-email").addEventListener("click", () => {
    navigator.clipboard.writeText(`Subject: ${c.subject}\n\n${c.body}`);
  });

  // 4. Audit JSON Tab
  const auditJson = JSON.stringify(d, null, 2);
  document.getElementById("subtab-audit").innerHTML = `
    <div style="display:flex;gap:8px;justify-content:flex-end;">
      <button type="button" id="btn-copy-json" class="btn-ghost btn-sm">Copy JSON</button>
      <button type="button" id="btn-download-json" class="btn-ghost btn-sm">Download Audit Report</button>
    </div>
    <pre class="code-block">${esc(auditJson)}</pre>
  `;
  document.getElementById("btn-copy-json").addEventListener("click", () => {
    navigator.clipboard.writeText(auditJson);
  });
  document.getElementById("btn-download-json").addEventListener("click", () => {
    const blob = new Blob([auditJson], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${d.run_id}_${d.submission.legal_entity_name.replace(/[^a-zA-Z0-9]+/g, "_")}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });

  switchSubtab("rules");
}

// ── Operations Dashboard ─────────────────────────────────────────────────────
async function refreshDashboardCount() {
  try {
    const res = await fetch("/api/runs?limit=1");
    const data = await res.json();
    document.getElementById("nav-run-count").textContent = String(data.metrics.total_runs || 0);
  } catch {
    // ignore
  }
}

async function loadDashboard() {
  const q = document.getElementById("dashboard-search").value.trim();
  const params = new URLSearchParams();
  if (state.activeStatusFilter) params.set("status", state.activeStatusFilter);
  if (q) params.set("q", q);

  const res = await fetch(`/api/runs?${params.toString()}`);
  const data = await res.json();
  const m = data.metrics;
  document.getElementById("nav-run-count").textContent = String(m.total_runs);

  document.getElementById("dashboard-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Total Processed Runs</div><div class="kpi-value">${m.total_runs}</div></div>
    <div class="kpi-card"><div class="kpi-label">Approved Vendors</div><div class="kpi-value" style="color:var(--green)">${m.approved}</div></div>
    <div class="kpi-card"><div class="kpi-label">Pending Action</div><div class="kpi-value" style="color:var(--amber)">${m.pending}</div></div>
    <div class="kpi-card"><div class="kpi-label">Rejected / Fraud Holds</div><div class="kpi-value" style="color:var(--red)">${m.rejected}</div></div>
    <div class="kpi-card"><div class="kpi-label">Avg Risk · Avg Latency</div><div class="kpi-value" style="font-size:20px;">${m.avg_risk_score} / 100 · ${m.avg_duration_ms} ms</div></div>
  `;

  const tbody = document.getElementById("runs-table-body");
  if (!data.runs.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="muted" style="text-align:center;padding:28px;">No onboarding runs recorded yet. Execute a scenario in Live Intake &amp; Run View.</td></tr>`;
    return;
  }

  tbody.innerHTML = data.runs
    .map(
      (r) => `
      <tr>
        <td><code>${esc(r.run_id)}</code></td>
        <td><strong>${esc(r.legal_entity_name)}</strong><div class="small muted">${esc(r.vendor_name)}</div></td>
        <td>${esc(r.country)}</td>
        <td><span class="pill pill-${esc(r.status)}">${esc(r.status)}</span></td>
        <td><strong>${r.risk_score}</strong>/100 <span class="small muted">(${esc(r.risk_tier)})</span></td>
        <td>${r.ai_mode === "openai_live" ? "OpenAI Live" : "Rules-Only"}</td>
        <td>${r.total_duration_ms} ms</td>
        <td class="small muted">${esc(formatTime(r.created_at))}</td>
        <td><button type="button" class="btn-ghost btn-sm inspect-run-btn" data-run-id="${esc(r.run_id)}">Inspect</button></td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll(".inspect-run-btn").forEach((btn) => {
    btn.addEventListener("click", () => inspectRun(btn.dataset.runId));
  });
}

async function inspectRun(runId) {
  const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`);
  if (!res.ok) return;
  const decision = await res.json();
  switchMainTab("live-run");
  populateForm(decision.submission);
  document.getElementById("stages-list").innerHTML = "";
  STAGES_TEMPLATE.forEach((st) => {
    const item = document.createElement("div");
    item.className = "stage-item";
    item.id = `stage-${st.stage_key}`;
    item.innerHTML = `<div class="stage-num">${st.stage_number}</div><div class="stage-body"><div class="stage-top"><div class="stage-title">${esc(st.stage_name)}</div><div class="stage-time"></div></div><div class="stage-summary"></div></div>`;
    document.getElementById("stages-list").appendChild(item);
  });
  (decision.stages || []).forEach(updateStageCard);
  renderDecision(decision);
}

// ── Vendor Registry & Rules Tab ──────────────────────────────────────────────
async function loadRegistry() {
  const res = await fetch("/api/registry");
  const data = await res.json();

  document.getElementById("registry-vendors-body").innerHTML = data.approved_vendors
    .map(
      (v) => `
      <tr>
        <td><code>${esc(v.vendor_id)}</code></td>
        <td><strong>${esc(v.legal_entity_name)}</strong></td>
        <td>${esc(v.country)}</td>
        <td>${esc(v.bank_name)} <div class="small muted"><code>${esc(v.bank_account_masked)}</code></div></td>
        <td>${esc(v.website_domain || "—")}</td>
      </tr>`
    )
    .join("");

  document.getElementById("registry-watchlist-body").innerHTML = data.watchlist
    .map(
      (w) => `
      <tr>
        <td><code>${esc(w.entry_id)}</code></td>
        <td><strong>${esc(w.entity_name)}</strong></td>
        <td>${esc(w.country)}</td>
        <td>${esc(w.list_source)}</td>
        <td class="small muted">${esc(w.sector)}</td>
      </tr>`
    )
    .join("");

  document.getElementById("registry-rules-body").innerHTML = data.rules_catalog
    .map(
      (r) => `
      <tr>
        <td><code>${esc(r.id)}</code></td>
        <td><strong>${esc(r.name)}</strong></td>
        <td class="muted">${esc(r.countries)}</td>
      </tr>`
    )
    .join("");
}

// ── Event Wiring ─────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", async () => {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchMainTab(btn.dataset.tab));
  });
  document.querySelectorAll(".subtab").forEach((btn) => {
    btn.addEventListener("click", () => switchSubtab(btn.dataset.subtab));
  });

  document.getElementById("mode-form-btn").addEventListener("click", () => setInputMode("form"));
  document.getElementById("mode-json-btn").addEventListener("click", () => setInputMode("json"));
  document.getElementById("btn-reset-form").addEventListener("click", resetBlankForm);
  document.getElementById("onboarding-form").addEventListener("submit", runLivePipeline);

  // Drag-and-drop & file browse
  const fileInput = document.getElementById("file-input");
  const dropzone = document.getElementById("dropzone");
  document.getElementById("btn-browse-files").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", (e) => {
    state.uploadedFiles.push(...Array.from(e.target.files || []));
    fileInput.value = "";
    renderAttachments();
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    state.uploadedFiles.push(...Array.from(e.dataTransfer.files || []));
    renderAttachments();
  });

  // Dashboard filters
  document.querySelectorAll("#status-filters .filter-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeStatusFilter = btn.dataset.status;
      document.querySelectorAll("#status-filters .filter-pill").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      loadDashboard();
    });
  });
  document.getElementById("dashboard-search").addEventListener("input", loadDashboard);
  document.getElementById("btn-refresh-dashboard").addEventListener("click", loadDashboard);

  // Modal wiring
  document.getElementById("btn-ai-settings").addEventListener("click", openAiModal);
  document.getElementById("btn-close-modal").addEventListener("click", closeAiModal);
  document.getElementById("btn-save-openai").addEventListener("click", saveAiSettings);
  document.getElementById("btn-test-openai").addEventListener("click", testAiConnection);

  await refreshAiStatus();
  await loadScenarios();
  await refreshDashboardCount();
});
