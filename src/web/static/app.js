const $ = (id) => document.getElementById(id);

function nextOrderId() {
  return `ORD-${Math.floor(1000 + Math.random() * 9000)}`;
}

function showToast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.className = isError ? "toast error" : "toast";
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 5000);
}

async function api(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `HTTP ${resp.status}`);
  }
  return data;
}

async function startOrder({ declined = false, timeoutSeconds = null }) {
  const orderId = ($("order-id").value || "").trim() || nextOrderId();
  const amount = Number($("order-amount").value) || 1500;
  const timeout = timeoutSeconds ?? (Number($("order-timeout").value) || 259200);
  try {
    const res = await api("/api/orders", {
      method: "POST",
      body: JSON.stringify({ order_id: orderId, amount, declined, timeout_seconds: timeout }),
    });
    showToast(`เริ่ม Workflow ${res.workflow_id} แล้ว`);
    $("order-id").value = nextOrderId();
    await refreshAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function shipOrder(orderId) {
  const tracking = `TRK-${orderId}`;
  try {
    await api(`/api/orders/${encodeURIComponent(orderId)}/ship`, {
      method: "POST",
      body: JSON.stringify({ tracking_no: tracking }),
    });
    showToast(`ส่ง Signal shipment_confirmed (${tracking}) ให้ ${orderId} แล้ว`);
    await refreshAll();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function showResult(orderId) {
  try {
    const res = await api(`/api/orders/${encodeURIComponent(orderId)}/result`);
    const summary = res.status
      ? `${orderId}: ${res.status} | ERP=${res.erp_doc_no || "-"} | Tracking=${res.tracking_no || "-"} | Reason=${res.reason || "-"} | Compensations=${(res.compensations || []).join(",") || "-"}`
      : `${orderId}: ${res.execution_status}`;
    showToast(summary, res.status === "FAILED");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function toggleOutage(system, currentlyDown) {
  try {
    await api(`/api/mock/outage/${system}`, {
      method: "POST",
      body: JSON.stringify({ down: !currentlyDown }),
    });
    showToast(`${system.toUpperCase()} → ${!currentlyDown ? "DOWN (503)" : "UP"}`, !currentlyDown);
    await refreshMock();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function refreshWorker() {
  try {
    const w = await api("/api/worker/status");
    const badge = w.running
      ? `<span class="badge b-ok">RUNNING (PID ${w.pid})</span>`
      : `<span class="badge b-err">STOPPED</span>`;
    const bug = w.notify_bug ? ` <span class="badge b-warn">NOTIFY_BUG=1</span>` : "";
    $("worker-status").innerHTML = `สถานะ Worker: ${badge}${bug}`;
  } catch (err) {
    $("worker-status").textContent = `Error: ${err.message}`;
  }
}

async function refreshMock() {
  try {
    const data = await api("/api/mock/stats");
    const outages = data.outages || {};
    $("outage-grid").innerHTML = Object.entries(outages)
      .map(([sys, down]) => `<button class="outage-pill ${down ? "down" : "up"}" data-sys="${sys}" data-down="${down}">${sys.toUpperCase()}: ${down ? "DOWN (503)" : "UP"}</button>`)
      .join("");
    $("outage-grid").querySelectorAll("button").forEach((btn) => {
      btn.onclick = () => toggleOutage(btn.dataset.sys, btn.dataset.down === "true");
    });

    const s = data.stats || {};
    const labels = [
      ["reservations", "จองสต็อก"],
      ["releases", "คืนสต็อก"],
      ["charges", "ตัดเงิน"],
      ["refunds", "คืนเงิน"],
      ["erp_docs", "เอกสาร ERP"],
      ["notifications", "แจ้งเตือน"],
      ["requests", "HTTP รวม"],
    ];
    $("stats-grid").innerHTML = labels
      .map(([k, lbl]) => `<div class="stat-box"><div class="stat-val">${s[k] ?? 0}</div><div class="stat-lbl">${lbl}</div></div>`)
      .join("");
  } catch (err) {
    $("outage-grid").textContent = `Mock service unavailable: ${err.message}`;
  }
}

function stepBadge(order) {
  const st = order.step || order.execution_status;
  if (order.execution_status === "COMPLETED") return `<span class="badge b-ok">${st}</span>`;
  if (st.includes("FAIL") || st.includes("TIMEOUT") || st === "WORKER_STOPPED") {
    return `<span class="badge b-err">${st}</span>`;
  }
  if (order.pending_activity) return `<span class="badge b-warn">${st}</span>`;
  return `<span class="badge b-run">${st}</span>`;
}

async function refreshOrders() {
  try {
    const orders = await api("/api/orders");
    if (!orders.length) {
      $("orders-tbody").innerHTML = `<tr><td colspan="4" class="muted">ยังไม่มี Order — กด "เริ่ม Order ปกติ" ด้านบนเพื่อลองรันได้เลย</td></tr>`;
      return;
    }
    $("orders-tbody").innerHTML = orders.map((o) => {
      const pendingInfo = o.pending_activity
        ? `<strong>${o.pending_activity}</strong> (attempt ${o.attempt || 1})<br><span class="muted">${o.last_error || ""}</span>`
        : `<span class="muted">—</span>`;
      const shipBtn = o.execution_status === "RUNNING"
        ? `<button class="btn btn-ok btn-sm" data-ship="${o.order_id}">ยืนยันส่งของ</button>`
        : `<button class="btn btn-ghost btn-sm" data-result="${o.order_id}">ดูผลลัพธ์</button>`;
      return `<tr>
        <td><strong>${o.order_id}</strong><br><span class="muted">${o.workflow_id}</span></td>
        <td>${stepBadge(o)}</td>
        <td>${pendingInfo}</td>
        <td class="btn-group">${shipBtn} <a class="btn btn-primary btn-sm" href="${o.ui_url}" target="_blank" rel="noopener">Temporal UI ↗</a></td>
      </tr>`;
    }).join("");
    $("orders-tbody").querySelectorAll("[data-ship]").forEach((b) => { b.onclick = () => shipOrder(b.dataset.ship); });
    $("orders-tbody").querySelectorAll("[data-result]").forEach((b) => { b.onclick = () => showResult(b.dataset.result); });
  } catch (err) {
    $("orders-tbody").innerHTML = `<tr><td colspan="4" class="muted">รอ Temporal Server พร้อม: ${err.message}</td></tr>`;
  }
}

async function refreshAll() {
  await Promise.all([refreshWorker(), refreshMock(), refreshOrders()]);
}

window.addEventListener("DOMContentLoaded", () => {
  $("order-id").value = nextOrderId();
  $("btn-start-ok").onclick = () => startOrder({ declined: false });
  $("btn-start-declined").onclick = () => startOrder({ declined: true });
  $("btn-start-timeout").onclick = () => startOrder({ declined: false, timeoutSeconds: 10 });
  $("btn-worker-start").onclick = () => api("/api/worker/start", { method: "POST", body: JSON.stringify({ notify_bug: false }) }).then(() => { showToast("เริ่ม Worker ปกติแล้ว"); return refreshAll(); });
  $("btn-worker-bug").onclick = () => api("/api/worker/start", { method: "POST", body: JSON.stringify({ notify_bug: true }) }).then(() => { showToast("เริ่ม Worker พร้อม NOTIFY_BUG=1 (F5)", true); return refreshAll(); });
  $("btn-worker-kill").onclick = () => api("/api/worker/kill", { method: "POST" }).then(() => { showToast("Kill Worker แล้ว (F1)", true); return refreshAll(); });
  $("btn-mock-reset").onclick = () => api("/api/mock/reset", { method: "POST" }).then(() => { showToast("Reset mock stats แล้ว"); return refreshMock(); });
  $("btn-refresh").onclick = refreshAll;
  refreshAll();
  setInterval(refreshAll, 3000);
});
