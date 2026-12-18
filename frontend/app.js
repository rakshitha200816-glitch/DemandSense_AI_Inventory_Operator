/* DemandSense AI Inventory Optimizer (UC-47) Frontend Controller */
const state = {
  token: localStorage.getItem("ds_token") || null,
  user: JSON.parse(localStorage.getItem("ds_user") || "null"),
  currentTab: "dashboard",
  latestRunId: null,
};

const TAB_META = {
  dashboard: ["Executive Operations Dashboard", "Real-time demand sensing, stockout protection, and buyer-controlled PO automation"],
  ingest: ["Upload Spreadsheets & Run AI Pipeline", "Ingest Weekly Sales & Upcoming Local Events/Holidays sheets (CSV/XLSX)"],
  forecasts: ["AI Demand Forecasts & Model Evaluation", "Chronological walk-forward validation (MAE, RMSE, WAPE) and event uplift traces"],
  reorders: ["Prioritized Stockout & Reorder Queue", "Deterministic reorder point, target stock, and MOQ/pack-size calculations"],
  overstock: ["Overstock & Clearance Review", "Excess inventory flagged for merchandising clearance review (no automatic price changes)"],
  "purchase-orders": ["Purchase Order Drafts & Buyer Review", "Supplier-grouped versioned drafts with one-click buyer confirmation"],
  emails: ["Buyer Notification Email Outbox", "Review drafted buyer emails and launch secure single-use review links"],
  audit: ["Audit Trail & Engine Configuration", "Immutable compliance history and configurable priority/threshold rules"],
};

function toast(msg, type = "info") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  document.getElementById("toast-container").appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

async function api(path, options = {}) {
  const headers = options.headers || {};
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  if (!(options.body instanceof FormData) && options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, { ...options, headers });
  const contentType = resp.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await resp.json() : await resp.text();
  if (!resp.ok) {
    const errMsg = (data && data.error) ? data.error : `HTTP ${resp.status}`;
    if (resp.status === 401 && !path.includes("/auth/login")) {
      logout();
    }
    throw new Error(errMsg);
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function switchTab(tabName) {
  state.currentTab = tabName;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `tab-${tabName}`);
  });
  const meta = TAB_META[tabName] || ["DemandSense AI", ""];
  document.getElementById("page-title").textContent = meta[0];
  document.getElementById("page-subtitle").textContent = meta[1];
  loadTabData(tabName);
}

async function loginWith(username, password) {
  const errBox = document.getElementById("login-error");
  errBox.classList.add("hidden");
  try {
    const res = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    state.token = res.access_token;
    state.user = res.user;
    localStorage.setItem("ds_token", state.token);
    localStorage.setItem("ds_user", JSON.stringify(state.user));
    enterApp();
  } catch (err) {
    errBox.textContent = err.message;
    errBox.classList.remove("hidden");
  }
}

function logout() {
  state.token = null;
  state.user = null;
  localStorage.removeItem("ds_token");
  localStorage.removeItem("ds_user");
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("login-screen").classList.remove("hidden");
}

function enterApp() {
  document.getElementById("login-screen").classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  document.getElementById("user-fullname").textContent = state.user.full_name;
  document.getElementById("user-role-badge").textContent = state.user.role;
  document.getElementById("user-avatar").textContent = state.user.full_name.charAt(0).toUpperCase();
  document.getElementById("btn-switch-buyer").style.display = state.user.role === "buyer" ? "none" : "inline-flex";
  const canRunPipeline = ["admin", "manager"].includes(state.user.role);
  document.getElementById("btn-quick-demo").style.display = canRunPipeline ? "inline-flex" : "none";
  refreshAll();
  checkUrlReviewHash();
}

async function refreshAll() {
  await loadDashboard();
  await loadTabData(state.currentTab);
}

async function loadTabData(tab) {
  try {
    if (tab === "dashboard") await loadDashboard();
    else if (tab === "ingest") await loadBatches();
    else if (tab === "forecasts") await loadForecasts();
    else if (tab === "reorders") await loadRecommendations("REORDER");
    else if (tab === "overstock") await loadRecommendations("OVERSTOCK_CLEARANCE");
    else if (tab === "purchase-orders") await loadPurchaseOrders();
    else if (tab === "emails") await loadEmails();
    else if (tab === "audit") await Promise.all([loadAudit(), loadConfig()]);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadDashboard() {
  const data = await api("/api/dashboard");
  const k = data.kpis;
  document.getElementById("kpi-skus").textContent = k.skus_analyzed;
  document.getElementById("kpi-skus-sub").textContent = `Catalog: ${k.skus_catalog} SKUs • ${k.sales_records} sales rows`;
  document.getElementById("kpi-stockout").textContent = k.stockout_risk_count;
  document.getElementById("kpi-high-sub").textContent = `${k.high_priority_count} High Priority`;
  document.getElementById("kpi-reorder-val").textContent = `$${k.total_reorder_value.toLocaleString(undefined, { minimumFractionDigits: 2 })}`;
  document.getElementById("kpi-overstock").textContent = k.overstock_count;
  document.getElementById("kpi-overstock-val").textContent = `$${k.overstock_value.toLocaleString(undefined, { minimumFractionDigits: 2 })} excess capital`;
  document.getElementById("kpi-pending-pos").textContent = k.pending_pos;
  document.getElementById("kpi-approved-sub").textContent = `${k.approved_pos} Approved`;

  document.getElementById("badge-reorders").textContent = k.stockout_risk_count;
  document.getElementById("badge-overstock").textContent = k.overstock_count;
  document.getElementById("badge-pos").textContent = k.pending_pos;

  if (data.latest_run) {
    state.latestRunId = data.latest_run.run_id;
    document.getElementById("dash-run-pill").textContent = `${data.latest_run.run_id} (${data.latest_run.horizon_days}d • ${data.latest_run.duration_ms}ms)`;
  }

  renderChart(data.chart_data || []);
  renderEvents(data.upcoming_events || []);
  renderUrgentTable(data.urgent_actions || []);
}

function renderChart(items) {
  const box = document.getElementById("demand-chart-box");
  if (!items.length) {
    box.innerHTML = `<div class="empty-state">No forecast data yet. Click <strong>Run Full Demo Pipeline</strong> above to generate forecasts and PO drafts.</div>`;
    return;
  }
  const maxVal = Math.max(...items.flatMap((i) => [i.predicted_demand, i.usable_stock, i.reorder_point, 10]));
  box.innerHTML = `
    <div style="display:flex;gap:14px;font-size:12px;margin-bottom:10px;color:var(--muted);">
      <span><span style="display:inline-block;width:10px;height:10px;background:#3b82f6;border-radius:2px;margin-right:4px;"></span>AI Predicted Demand</span>
      <span><span style="display:inline-block;width:10px;height:10px;background:#10b981;border-radius:2px;margin-right:4px;"></span>Usable + Incoming Stock</span>
    </div>
    ${items.map((it) => {
      const demPct = Math.min(100, (it.predicted_demand / maxVal) * 100);
      const stkPct = Math.min(100, (it.usable_stock / maxVal) * 100);
      const stkColor = it.action_type === "REORDER" ? "#ef4444" : it.action_type === "OVERSTOCK_CLEARANCE" ? "#f59e0b" : "#10b981";
      return `
        <div style="margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
            <span><strong>${escapeHtml(it.product_id)}</strong> ${escapeHtml(it.name)}</span>
            <span class="muted">Demand: ${it.predicted_demand} | Stock: ${it.usable_stock}</span>
          </div>
          <div style="background:#0b1120;border-radius:5px;padding:3px;">
            <div style="height:7px;width:${demPct}%;background:#3b82f6;border-radius:3px;margin-bottom:3px;"></div>
            <div style="height:7px;width:${stkPct}%;background:${stkColor};border-radius:3px;"></div>
          </div>
        </div>
      `;
    }).join("")}
  `;
}

function renderEvents(events) {
  const el = document.getElementById("dash-events-list");
  if (!events.length) {
    el.innerHTML = `<div class="empty-state">No upcoming events loaded in active horizon.</div>`;
    return;
  }
  el.innerHTML = events.map((ev) => `
    <div class="event-item">
      <div>
        <div class="event-name">${escapeHtml(ev.name)}</div>
        <div class="event-meta">${escapeHtml(ev.date)} • ${escapeHtml(ev.location)} • Category: ${escapeHtml(ev.relevant_category || "All")}</div>
      </div>
      <span class="pill info">${ev.impact_factor !== null ? `+${Math.round(ev.impact_factor * 100)}% uplift` : "Unconfigured"}</span>
    </div>
  `).join("");
}

function renderUrgentTable(rows) {
  const tbody = document.getElementById("dash-urgent-tbody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="empty-state">No stockout-risk items yet. Run the forecasting workflow to populate actions.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((r) => `
    <tr>
      <td><span class="badge ${r.priority}">${r.priority}</span></td>
      <td><strong>${escapeHtml(r.product_id)}</strong><br><span class="muted">${escapeHtml(r.product_name)}</span></td>
      <td>${escapeHtml(r.supplier_name)}</td>
      <td>${r.usable_stock}</td>
      <td>${r.days_of_cover}d</td>
      <td><strong>${r.suggested_qty}</strong></td>
      <td>$${r.estimated_cost.toFixed(2)}</td>
      <td class="muted">${escapeHtml(r.rationale)}</td>
    </tr>
  `).join("");
}

async function uploadSheet(kind) {
  const input = document.getElementById(kind === "sales" ? "file-sales" : "file-events");
  const reportEl = document.getElementById(kind === "sales" ? "sales-upload-report" : "events-upload-report");
  if (!input.files.length) {
    toast(`Select a CSV or XLSX ${kind} file first.`, "error");
    return;
  }
  const fd = new FormData();
  fd.append("file", input.files[0]);
  try {
    const res = await api(`/api/uploads/${kind}`, { method: "POST", body: fd });
    reportEl.classList.remove("hidden");
    reportEl.innerHTML = `
      <strong>${res.status}</strong> — Accepted: <strong>${res.accepted_rows}</strong> / ${res.total_rows} | Rejected: <strong>${res.rejected_rows}</strong><br>
      <span class="muted">Batch ${res.batch_id} • SHA-256: <code>${res.file_hash.slice(0, 16)}...</code></span>
      ${res.rejected_details.length ? `<div style="margin-top:6px;color:#fca5a5;">${res.rejected_details.slice(0, 3).map((d) => `Row ${d.row}: ${escapeHtml(d.reason)}`).join("<br>")}</div>` : ""}
    `;
    toast(`Uploaded ${kind} sheet (${res.accepted_rows} accepted).`, "success");
    loadBatches();
  } catch (err) {
    reportEl.classList.remove("hidden");
    reportEl.innerHTML = `<span style="color:#fca5a5;"><strong>Validation Error:</strong> ${escapeHtml(err.message)}</span>`;
    toast(err.message, "error");
  }
}

async function loadBatches() {
  const rows = await api("/api/uploads/batches");
  const tbody = document.getElementById("batches-tbody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No spreadsheets imported yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((b) => `
    <tr>
      <td><code>${b.batch_id}</code></td>
      <td>${b.file_type.toUpperCase()}</td>
      <td>${escapeHtml(b.filename)}</td>
      <td>${b.accepted_rows} / ${b.total_rows}</td>
      <td>${b.rejected_rows}</td>
      <td><span class="badge ${b.rejected_rows > 0 ? "MEDIUM" : "OK"}">${b.status}</span></td>
      <td><code>${b.file_hash.slice(0, 14)}...</code></td>
    </tr>
  `).join("");
}

async function runForecast() {
  const horizon = parseInt(document.getElementById("forecast-horizon").value, 10);
  const strategy = document.getElementById("forecast-strategy").value;
  const box = document.getElementById("forecast-run-summary");
  try {
    const res = await api("/api/forecast-runs", {
      method: "POST",
      body: JSON.stringify({ horizon_days: horizon, model_strategy: strategy }),
    });
    const r = res.run;
    state.latestRunId = r.run_id;
    box.classList.remove("hidden");
    box.innerHTML = `
      <strong>Forecast Run ${r.run_id} Completed in ${r.duration_ms}ms</strong><br>
      Horizon: ${r.horizon_start} to ${r.horizon_end} (${r.horizon_days}d) •
      SKUs Analyzed: <strong>${res.recommendations_count}</strong> •
      Reorder Alerts: <strong>${res.reorder_count}</strong> •
      Overstock Flags: <strong>${res.overstock_count}</strong> •
      Aggregate WAPE: <strong>${r.metrics.aggregate_wape !== null ? (r.metrics.aggregate_wape * 100).toFixed(1) + "%" : "N/A"}</strong>
    `;
    toast(`Forecast ${r.run_id} completed (${res.reorder_count} reorders, ${res.overstock_count} overstock).`, "success");
    await loadDashboard();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function generatePOs() {
  try {
    const res = await api("/api/purchase-orders/drafts", {
      method: "POST",
      body: JSON.stringify({ run_id: state.latestRunId, send_emails: true }),
    });
    toast(`Created ${res.drafts_created} supplier-grouped PO draft(s) and notified Store Buyer.`, "success");
    await loadDashboard();
    switchTab("purchase-orders");
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadForecasts() {
  const runs = await api("/api/forecast-runs");
  if (!runs.length) {
    document.getElementById("forecasts-tbody").innerHTML = `<tr><td colspan="9" class="empty-state">No forecast runs yet.</td></tr>`;
    return;
  }
  const latest = runs[0];
  const detail = await api(`/api/forecast-runs/${latest.run_id}`);
  const m = detail.run.metrics || {};
  document.getElementById("forecast-meta-line").textContent =
    `Run ${detail.run.run_id} • Horizon: ${detail.run.horizon_start} → ${detail.run.horizon_end} • Agg MAE: ${m.aggregate_mae ?? "—"} • WAPE: ${m.aggregate_wape !== null && m.aggregate_wape !== undefined ? (m.aggregate_wape * 100).toFixed(1) + "%" : "—"}`;

  const comp = m.model_comparison || {};
  document.getElementById("model-comparison-pills").innerHTML = Object.entries(comp).map(([name, vals]) =>
    `<span class="pill">${name}: MAE ${vals.mae} / WAPE ${(vals.wape * 100).toFixed(1)}%</span>`
  ).join("");

  document.getElementById("forecasts-tbody").innerHTML = detail.results.map((r) => `
    <tr>
      <td><strong>${escapeHtml(r.product_id)}</strong><br><span class="muted">${escapeHtml(r.product_name)}</span></td>
      <td>${escapeHtml(r.category)}</td>
      <td><code>${escapeHtml(r.model_used)}</code></td>
      <td>${r.baseline_units}</td>
      <td>${r.event_uplift_pct ? `+${(r.event_uplift_pct * 100).toFixed(0)}%` : "0%"}</td>
      <td><strong>${r.predicted_units}</strong></td>
      <td>${r.avg_daily_demand}/day</td>
      <td>${r.mae !== null ? `${r.mae} / ${(r.wape * 100).toFixed(1)}%` : "N/A"}</td>
      <td>
        <span class="badge ${r.quality_flag}">${r.quality_flag}</span>
        <div class="muted" style="font-size:11.5px;margin-top:4px;">${escapeHtml(r.confidence_note)}</div>
      </td>
    </tr>
  `).join("");
}

async function loadRecommendations(actionType) {
  const prio = actionType === "REORDER" ? document.getElementById("filter-reorder-priority").value : "";
  const qs = new URLSearchParams({ action_type: actionType });
  if (prio) qs.set("priority", prio);
  const res = await api(`/api/recommendations?${qs.toString()}`);

  if (actionType === "REORDER") {
    const tbody = document.getElementById("reorders-tbody");
    if (!res.items.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No reorder recommendations match filter.</td></tr>`;
      return;
    }
    tbody.innerHTML = res.items.map((r) => `
      <tr>
        <td><span class="badge ${r.priority}">${r.priority}</span></td>
        <td><strong>${r.priority_score}</strong></td>
        <td><strong>${escapeHtml(r.product_id)}</strong><br><span class="muted">${escapeHtml(r.product_name)}</span></td>
        <td>${escapeHtml(r.supplier_name)}<br><span class="muted">LT ${r.lead_time_days}d • MOQ ${r.moq} • Pack ${r.pack_size}</span></td>
        <td>${r.usable_stock} + ${r.confirmed_incoming}</td>
        <td>${r.reorder_point} / ${r.target_stock_level}</td>
        <td>${r.days_of_cover}d</td>
        <td><strong>${r.suggested_qty}</strong></td>
        <td>$${r.estimated_cost.toFixed(2)}</td>
        <td class="muted">${escapeHtml(r.rationale)}</td>
      </tr>
    `).join("");
  } else {
    const tbody = document.getElementById("overstock-tbody");
    if (!res.items.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-state">No overstock clearance flags detected.</td></tr>`;
      return;
    }
    tbody.innerHTML = res.items.map((r) => `
      <tr>
        <td><span class="badge ${r.priority}">${r.priority}</span></td>
        <td><strong>${escapeHtml(r.product_id)}</strong><br><span class="muted">${escapeHtml(r.product_name)}</span></td>
        <td>${escapeHtml(r.category)}</td>
        <td>${r.usable_stock + r.confirmed_incoming}</td>
        <td>${r.target_stock_level}</td>
        <td><strong>+${r.projected_surplus.toFixed(0)}</strong></td>
        <td>${r.days_of_cover}d</td>
        <td>$${(r.projected_surplus * r.unit_cost).toFixed(2)}</td>
        <td class="muted">${escapeHtml(r.rationale)}</td>
      </tr>
    `).join("");
  }
}

async function loadPurchaseOrders() {
  const pos = await api("/api/purchase-orders");
  const container = document.getElementById("po-list-container");
  if (!pos.length) {
    container.innerHTML = `<div class="empty-state">No Purchase Order drafts generated yet. Run a forecast and click "Create PO Drafts".</div>`;
    return;
  }
  const isBuyer = state.user && state.user.role === "buyer";
  container.innerHTML = pos.map((po) => renderPOCardHtml(po, isBuyer, null)).join("");
}

function renderPOCardHtml(po, isBuyer, reviewToken) {
  const editable = isBuyer && po.status === "PENDING_BUYER";
  const prefix = reviewToken ? "modal-" : "";
  return `
    <div class="po-card" id="${prefix}po-${po.po_id}">
      <div class="po-top">
        <div>
          <div class="po-title">${po.po_id} <span class="pill">v${po.version}</span> <span class="badge ${po.highest_priority}">${po.highest_priority}</span> <span class="badge ${po.status}">${po.status}</span></div>
          <div class="po-meta">Supplier: <strong>${escapeHtml(po.supplier_name)}</strong> (Lead Time: ${po.lead_time_days}d) • Email: <span class="badge ${po.email_status}">${po.email_status}</span></div>
          ${po.decided_by ? `<div class="po-meta" style="margin-top:4px;">Decision by <strong>${escapeHtml(po.decided_by)}</strong> at ${po.decided_at}: "${escapeHtml(po.decision_comment || "")}"</div>` : ""}
        </div>
        <div style="text-align:right;">
          <div class="muted">Estimated Total</div>
          <div style="font-size:20px;font-weight:800;">$${po.estimated_total.toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
        </div>
      </div>
      <div class="table-wrap">
        <table class="data-table compact">
          <thead>
            <tr>
              <th>Priority</th>
              <th>SKU</th>
              <th>Unit Cost</th>
              <th style="text-align:right;">Quantity</th>
              <th style="text-align:right;">Line Total</th>
              <th>Rationale</th>
            </tr>
          </thead>
          <tbody>
            ${po.lines.map((ln) => `
              <tr>
                <td><span class="badge ${ln.priority}">${ln.priority}</span></td>
                <td><strong>${escapeHtml(ln.product_id)}</strong><br><span class="muted">${escapeHtml(ln.product_name)}</span></td>
                <td>$${ln.unit_cost.toFixed(2)}</td>
                <td style="text-align:right;">
                  ${editable ? `<input type="number" min="0" class="qty-input" data-po="${po.po_id}" data-line="${ln.po_line_id}" value="${ln.quantity}" />` : `<strong>${ln.quantity}</strong>`}
                </td>
                <td style="text-align:right;"><strong>$${ln.line_total.toFixed(2)}</strong></td>
                <td class="muted">${escapeHtml(ln.rationale)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
      <div class="po-actions">
        ${editable ? `
          <input type="text" id="${prefix}comment-${po.po_id}" class="comment-input" placeholder="Buyer approval note or rejection reason..." />
          <button class="btn btn-secondary btn-sm" onclick="savePOEdits('${po.po_id}', ${po.version}, '${prefix}')">Save Qty Edits (Bump Version)</button>
          <button class="btn btn-success btn-sm" onclick="approvePO('${po.po_id}', ${po.version}, '${prefix}', ${reviewToken ? `'${reviewToken}'` : "null"})">One-Click Confirm &amp; Approve</button>
          <button class="btn btn-danger btn-sm" onclick="rejectPO('${po.po_id}', ${po.version}, '${prefix}', ${reviewToken ? `'${reviewToken}'` : "null"})">Reject Draft</button>
        ` : po.status === "PENDING_BUYER" ? `
          <span class="muted">Awaiting Store Buyer authorization. Switch to <strong>Buyer</strong> role to approve/edit/reject.</span>
          <button class="btn btn-outline btn-sm" onclick="resendPOEmail('${po.po_id}')">Resend Buyer Email</button>
        ` : `
          <span class="muted">Draft finalized (${po.status}).</span>
        `}
      </div>
    </div>
  `;
}

async function savePOEdits(poId, version, prefix) {
  const inputs = document.querySelectorAll(`#${prefix}po-${poId} .qty-input`);
  const lines = Array.from(inputs).map((inp) => ({ po_line_id: inp.dataset.line, quantity: parseInt(inp.value, 10) || 0 }));
  const comment = (document.getElementById(`${prefix}comment-${poId}`) || {}).value || "";
  try {
    const updated = await api(`/api/purchase-orders/${poId}`, {
      method: "PATCH",
      body: JSON.stringify({ version, lines, comment }),
    });
    toast(`Updated ${poId} to v${updated.version} ($${updated.estimated_total.toFixed(2)}).`, "success");
    await loadPurchaseOrders();
    if (prefix) closeReviewModal();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function approvePO(poId, version, prefix, reviewToken) {
  const comment = (document.getElementById(`${prefix}comment-${poId}`) || {}).value || "One-click confirmed by Store Buyer.";
  try {
    const res = await api(`/api/purchase-orders/${poId}/approve`, {
      method: "POST",
      body: JSON.stringify({ version, comment, review_token: reviewToken }),
    });
    toast(res.message, "success");
    if (prefix) closeReviewModal();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function rejectPO(poId, version, prefix, reviewToken) {
  const comment = (document.getElementById(`${prefix}comment-${poId}`) || {}).value || "";
  if (!comment.trim()) {
    toast("Please enter a rejection reason in the comment field.", "error");
    return;
  }
  try {
    const res = await api(`/api/purchase-orders/${poId}/reject`, {
      method: "POST",
      body: JSON.stringify({ version, comment, review_token: reviewToken }),
    });
    toast(res.message, "success");
    if (prefix) closeReviewModal();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function resendPOEmail(poId) {
  try {
    const res = await api(`/api/purchase-orders/${poId}/send-email`, { method: "POST", body: JSON.stringify({}) });
    toast(`Email ${res.status} for ${poId}.`, "success");
    await loadPurchaseOrders();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadEmails() {
  const emails = await api("/api/emails");
  const container = document.getElementById("emails-container");
  if (!emails.length) {
    container.innerHTML = `<div class="empty-state">No emails dispatched yet. Generate PO drafts to preview buyer notifications.</div>`;
    return;
  }
  container.innerHTML = emails.map((e) => {
    const tokenPart = (e.review_link.split("token=")[1] || "");
    return `
      <div class="email-card">
        <div class="po-top">
          <div>
            <strong>${escapeHtml(e.subject)}</strong>
            <div class="po-meta">To: ${escapeHtml(e.recipient_email)} • PO: <code>${e.po_id}</code> • <span class="badge ${e.status}">${e.status}</span> • ${e.sent_at}</div>
            ${e.error_message ? `<div style="color:#fca5a5;font-size:12px;">${escapeHtml(e.error_message)}</div>` : ""}
          </div>
          <button class="btn btn-primary btn-sm" onclick="openReviewModal('${tokenPart}')">Open Secure Review Link</button>
        </div>
        <div class="email-preview-frame">${e.body_html}</div>
      </div>
    `;
  }).join("");
}

async function openReviewModal(token) {
  if (!token) return;
  try {
    const res = await api(`/api/purchase-orders/review-token?token=${encodeURIComponent(token)}`);
    const isBuyer = state.user && state.user.role === "buyer";
    document.getElementById("review-modal-title").textContent = `Buyer Review: ${res.purchase_order.po_id} (v${res.purchase_order.version})`;
    document.getElementById("review-modal-body").innerHTML = renderPOCardHtml(res.purchase_order, isBuyer, token);
    document.getElementById("review-modal").classList.remove("hidden");
  } catch (err) {
    toast(err.message, "error");
  }
}

function closeReviewModal() {
  document.getElementById("review-modal").classList.add("hidden");
  if (window.location.hash.startsWith("#review")) {
    history.replaceState(null, "", "/");
  }
}

function checkUrlReviewHash() {
  if (window.location.hash.startsWith("#review")) {
    const params = new URLSearchParams(window.location.hash.split("?")[1] || "");
    const token = params.get("token");
    if (token) openReviewModal(token);
  }
}

async function loadAudit() {
  const logs = await api("/api/audit");
  document.getElementById("audit-tbody").innerHTML = logs.map((a) => `
    <tr>
      <td>${a.timestamp.replace("T", " ").slice(0, 19)}</td>
      <td><strong>${escapeHtml(a.actor_id)}</strong> (${escapeHtml(a.actor_role)})</td>
      <td><code>${escapeHtml(a.action)}</code></td>
      <td>${a.po_id ? `<code>${a.po_id}</code>` : "—"}</td>
      <td class="muted">${escapeHtml(a.comment || "")}</td>
    </tr>
  `).join("");
}

async function loadConfig() {
  const rows = await api("/api/config");
  const isAdmin = state.user && state.user.role === "admin";
  document.getElementById("btn-save-config").style.display = isAdmin ? "inline-flex" : "none";
  document.getElementById("config-form").innerHTML = rows.map((r) => `
    <div class="config-row">
      <div>
        <strong>${escapeHtml(r.key)}</strong>
        <div class="muted" style="font-size:11.5px;">${escapeHtml(r.description)}</div>
      </div>
      <input type="number" step="0.01" class="cfg-input" data-key="${escapeHtml(r.key)}" value="${escapeHtml(r.value)}" ${isAdmin ? "" : "disabled"} />
    </div>
  `).join("");
}

async function saveConfig() {
  const settings = {};
  document.querySelectorAll(".cfg-input").forEach((inp) => { settings[inp.dataset.key] = inp.value; });
  try {
    await api("/api/config", { method: "PUT", body: JSON.stringify({ settings }) });
    toast("Inventory & Priority parameters updated.", "success");
    loadAudit();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function downloadTemplate(kind, format) {
  try {
    const resp = await fetch(`/api/templates/${kind}?format=${format}`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!resp.ok) throw new Error("Failed to download template.");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${kind}_template.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function exportRecommendationsCSV() {
  try {
    const resp = await fetch(`/api/export/recommendations${state.latestRunId ? `?run_id=${state.latestRunId}` : ""}`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!resp.ok) throw new Error("No recommendations to export.");
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `demandsense_recommendations.csv`;
    a.click();
    URL.revokeObjectURL(url);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function runFullDemoPipeline() {
  try {
    toast("Loading UC-47 sample sales & events, running AI forecast & creating PO drafts...");
    await api("/api/uploads/load-sample", { method: "POST" });
    const frc = await api("/api/forecast-runs", {
      method: "POST",
      body: JSON.stringify({ horizon_days: 14, model_strategy: "auto" }),
    });
    state.latestRunId = frc.run.run_id;
    await api("/api/purchase-orders/drafts", {
      method: "POST",
      body: JSON.stringify({ run_id: frc.run.run_id, send_emails: true }),
    });
    toast(`Demo pipeline complete: ${frc.reorder_count} reorders, ${frc.overstock_count} overstock items, PO drafts emailed!`, "success");
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

// Event Bindings
document.getElementById("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  loginWith(document.getElementById("login-username").value.trim(), document.getElementById("login-password").value);
});

document.querySelectorAll(".role-chip").forEach((btn) => {
  btn.addEventListener("click", () => loginWith(btn.dataset.user, btn.dataset.pass));
});

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

document.getElementById("btn-logout").addEventListener("click", logout);
document.getElementById("btn-switch-buyer").addEventListener("click", () => loginWith("buyer", "buyer123"));
document.getElementById("btn-refresh-all").addEventListener("click", refreshAll);
document.getElementById("btn-quick-demo").addEventListener("click", runFullDemoPipeline);
document.getElementById("btn-load-sample").addEventListener("click", async () => {
  try {
    const res = await api("/api/uploads/load-sample", { method: "POST" });
    toast(`Loaded ${res.sales_report.accepted_rows} sales rows & ${res.events_report.accepted_rows} events.`, "success");
    await Promise.all([loadBatches(), loadDashboard()]);
  } catch (err) {
    toast(err.message, "error");
  }
});
document.getElementById("btn-upload-sales").addEventListener("click", () => uploadSheet("sales"));
document.getElementById("btn-upload-events").addEventListener("click", () => uploadSheet("events"));
document.getElementById("btn-run-forecast").addEventListener("click", runForecast);
document.getElementById("btn-generate-pos").addEventListener("click", generatePOs);
document.getElementById("btn-draft-from-queue").addEventListener("click", generatePOs);
document.getElementById("btn-new-drafts").addEventListener("click", generatePOs);
document.getElementById("btn-export-csv").addEventListener("click", exportRecommendationsCSV);
document.getElementById("filter-reorder-priority").addEventListener("change", () => loadRecommendations("REORDER"));
document.getElementById("btn-save-config").addEventListener("click", saveConfig);
document.getElementById("btn-close-review").addEventListener("click", closeReviewModal);
window.addEventListener("hashchange", checkUrlReviewHash);

// Bootstrap
if (state.token && state.user) {
  enterApp();
}
