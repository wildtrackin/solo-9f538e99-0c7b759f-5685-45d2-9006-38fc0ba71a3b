// 异或馈线立方体工作台前端（原生 JS，无外部依赖）
"use strict";

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function setMsg(el, text, ok) {
  el.textContent = text;
  el.className = "msg " + (ok ? "ok" : "err");
}

function parseStates(text, m) {
  const states = text.split(",").map((s) => s.trim()).filter(Boolean);
  if (states.length !== m) throw new Error(`通道态数量须为 M=${m}`);
  if (!states.every((s) => ["F", "0", "1"].includes(s)))
    throw new Error("通道态只能取 F/0/1");
  return states;
}

function parseUnits(text, n) {
  const groups = text.split(";").map((g) => g.trim()).filter(Boolean);
  if (groups.length !== n) throw new Error(`单元行数须为 N=${n}`);
  return groups.map((g) => {
    const chans = g.split(",").map((c) => {
      const v = Number(c.trim());
      if (!Number.isInteger(v)) throw new Error("通道号必须是整数");
      return v;
    });
    if (chans.length === 0) throw new Error("每单元至少接 1 个通道");
    if (new Set(chans).size !== chans.length)
      throw new Error("单元所接通道必须互异");
    return chans;
  });
}

function parsePairs(text) {
  const groups = text.split(";").map((g) => g.trim()).filter(Boolean);
  if (groups.length === 0) throw new Error("至少选择 1 个单元");
  const pairs = groups.map((g) => {
    const [u, t] = g.split(":").map((x) => x.trim());
    const ui = Number(u), ti = Number(t);
    if (!Number.isInteger(ui) || ![0, 1].includes(ti))
      throw new Error("每条形如 单元号:0/1");
    return [ui, ti];
  });
  if (new Set(pairs.map((p) => p[0])).size !== pairs.length)
    throw new Error("所选单元必须互异");
  return pairs;
}

// ---------------- 配置 ----------------
$("cfg-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const msg = $("cfg-msg");
  try {
    const m = Number($("cfg-m").value);
    const n = Number($("cfg-n").value);
    const p = Number($("cfg-p").value);
    const channel_states = parseStates($("cfg-states").value, m);
    const units = parseUnits($("cfg-units").value, n);
    const data = await api("/api/reconfigure", {
      method: "POST",
      body: { m, n, p, channel_states, units },
    });
    setMsg(msg, data.message, true);
    render(data.state);
  } catch (err) {
    setMsg(msg, "拒收：" + err.message, false);
  }
});

$("btn-channel").addEventListener("click", async () => {
  try {
    const data = await api("/api/channel", {
      method: "POST",
      body: {
        channel: Number($("ch-id").value),
        state: $("ch-state").value,
      },
    });
    setMsg($("cfg-msg"), data.message, true);
    render(data.state);
  } catch (err) {
    setMsg($("cfg-msg"), "拒收：" + err.message, false);
  }
});

$("btn-p").addEventListener("click", async () => {
  try {
    const data = await api("/api/p", {
      method: "POST",
      body: { p: Number($("new-p").value) },
    });
    setMsg($("cfg-msg"), data.message, true);
    render(data.state);
  } catch (err) {
    setMsg($("cfg-msg"), "拒收：" + err.message, false);
  }
});

// ---------------- 立方体 ----------------
$("cube-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const msg = $("cube-msg");
  try {
    const pairs = parsePairs($("cube-pairs").value);
    const data = await api("/api/cubes", {
      method: "POST",
      body: { name: $("cube-name").value.trim(), pairs },
    });
    setMsg(msg, data.message, data.stored);
    if (data.stored) {
      const state = await api("/api/state");
      render(state);
    }
  } catch (err) {
    setMsg(msg, "拒收：" + err.message, false);
  }
});

// ---------------- 渲染 ----------------
function verdictLabel(v) {
  return { enabled: "启用", over_limit: "超限", contradiction: "矛盾" }[v] || v;
}

async function showProof(name) {
  const view = $("proof-view");
  try {
    const data = await api(`/api/cubes/${encodeURIComponent(name)}/proof`);
    view.textContent = data.proof;
    view.classList.remove("hidden");
    view.scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    view.textContent = "证明读取失败：" + err.message;
    view.classList.remove("hidden");
  }
}

function render(state) {
  const body = $("lib-body");
  $("lib-count").textContent = `${state.library_size}/${state.library_limit}`;
  if (!state.configured) {
    body.innerHTML = '<tr><td colspan="8" class="muted">尚未配置网络</td></tr>';
    return;
  }
  if (state.cubes.length === 0) {
    body.innerHTML = '<tr><td colspan="8" class="muted">库为空（超限/矛盾立方体不入库）</td></tr>';
    return;
  }
  body.innerHTML = "";
  for (const c of state.cubes) {
    const tr = document.createElement("tr");
    const sel = c.selected.map((u, i) => `${u}:${c.targets[i]}`).join("; ");
    const coq = c.coq_ok
      ? `<span class="coq-ok">已核验</span>`
      : `<span class="coq-bad">${escapeHtml(c.coq_detail || "失败")}</span>`;
    tr.innerHTML = `
      <td>${escapeHtml(c.name)}</td>
      <td>${escapeHtml(sel)}</td>
      <td class="verdict-${c.verdict}">${verdictLabel(c.verdict)}</td>
      <td>${c.ones.length ? "[" + c.ones.join(",") + "]" : "—"}</td>
      <td>${c.weight >= 0 ? c.weight : "—"}</td>
      <td>${c.elapsed_ms}</td>
      <td>${coq}</td>
      <td><a data-name="${escapeHtml(c.name)}">查看 Coq 证明</a></td>`;
    tr.querySelector("a").addEventListener("click", () =>
      showProof(c.name));
    body.appendChild(tr);
  }
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

async function refresh() {
  try {
    const [health, state] = await Promise.all(
      [api("/api/health"), api("/api/state")]);
    const h = $("health");
    h.textContent = health.coqc_available
      ? "服务在线 · coqc 核验已启用"
      : "服务在线 · coqc 不可用（静态核验模式）";
    h.className = "badge ok";
    render(state);
  } catch (err) {
    const h = $("health");
    h.textContent = "服务不可用：" + err.message;
    h.className = "badge err";
  }
}

refresh();
setInterval(refresh, 4000);
