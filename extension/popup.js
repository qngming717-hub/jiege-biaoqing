"use strict";

const scanner = globalThis.__DY_SCANNER__;

function escapeHtml(v) {
  return String(v == null ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function setMsg(id, text, color) {
  const el = document.getElementById(id);
  el.style.color = color || "#94a3b8";
  el.textContent = text;
}

function render() {
  chrome.storage.local.get(
    [
      "backendUrl",
      "apiToken",
      "includeSelfMessages",
      "autoClickUnread",
      "lastBackendStatus",
      "probeLogs",
      "totalCapturedCount",
      "scanStatus",
    ],
    (res) => {
      const url = res.backendUrl || "http://127.0.0.1:8765";
      const token = String(res.apiToken || "").trim();
      const paired = Boolean(token);

      document.getElementById("backendUrl").value = url;
      document.getElementById("apiToken").value = token;
      document.getElementById("includeSelfMessages").checked =
        res.includeSelfMessages === undefined ? true : Boolean(res.includeSelfMessages);
      document.getElementById("autoClickUnread").checked = Boolean(res.autoClickUnread);

      const pill = document.getElementById("connPill");
      pill.textContent = paired ? "已配对" : "未配对";
      pill.className = "pill" + (paired ? " ok" : "");

      if (res.scanStatus) {
        document.getElementById("scanStatus").textContent =
          new Date(res.scanStatus.ts).toLocaleTimeString() + " · " + res.scanStatus.detail;
      }

      const st = res.lastBackendStatus;
      const total = Number(res.totalCapturedCount || 0);
      const stEl = document.getElementById("backendStatus");
      if (!paired) {
        stEl.textContent = "请先输入电脑控制台的 6 位配对码完成连接";
      } else if (st) {
        const t = new Date(st.ts).toLocaleTimeString();
        stEl.textContent = `后端：${st.ok ? "正常" : "异常"} (${st.status}) | 累计入库 ${total} 张 | ${t}`;
      } else {
        stEl.textContent = `已配对 (${url}) | 累计入库 ${total} 张`;
      }

      const logs = Array.isArray(res.probeLogs) ? res.probeLogs : [];
      const listEl = document.getElementById("probeList");
      if (!logs.length) {
        listEl.textContent = "暂无记录，打开抖音私信页或点击「立刻扫描私信」。";
      } else {
        listEl.innerHTML = logs
          .map((p) => {
            const t = escapeHtml(new Date(p.ts).toLocaleTimeString());
            const cleanUrl = escapeHtml(String(p.url || "").slice(0, 96));
            return `<div class="probe-item">[${t}] <b>${escapeHtml(p.type)}</b> ${escapeHtml(p.note || "")}<br/>${cleanUrl}</div>`;
          })
          .join("");
      }
    }
  );
}

chrome.storage.onChanged.addListener(() => render());

document.getElementById("pairBtn").addEventListener("click", async () => {
  const code = document.getElementById("pairCode").value.trim();
  const url = document.getElementById("backendUrl").value.trim() || "http://127.0.0.1:8765";
  setMsg("pairMsg", "正在配对…", "#38bdf8");
  const r = await scanner.pairWithCode(code, url);
  if (r.ok) {
    document.getElementById("pairCode").value = "";
    setMsg("pairMsg", `配对成功！已连接 ${r.backendUrl}`, "#4ade80");
    render();
  } else {
    setMsg("pairMsg", r.error || "配对失败", "#f87171");
  }
});

document.getElementById("includeSelfMessages").addEventListener("change", (e) => {
  chrome.storage.local.set({ includeSelfMessages: e.target.checked });
  setMsg("actionMsg", e.target.checked ? "已开启：同时采集我发出的表情" : "已关闭：仅采集对方发来的表情", "#4ade80");
});

document.getElementById("autoClickUnread").addEventListener("change", (e) => {
  chrome.storage.local.set({ autoClickUnread: e.target.checked });
  setMsg("actionMsg", e.target.checked ? "已开启自动切换未读私信" : "已关闭自动切换未读私信", "#4ade80");
});

document.getElementById("saveManualBtn").addEventListener("click", () => {
  const backendUrl = document.getElementById("backendUrl").value.trim() || "http://127.0.0.1:8765";
  const apiToken = document.getElementById("apiToken").value.trim();
  chrome.storage.local.set({ backendUrl, apiToken }, () => {
    setMsg("actionMsg", "手动配置已保存", "#4ade80");
    render();
  });
});

document.getElementById("openConsoleBtn").addEventListener("click", () => {
  const backendUrl = (document.getElementById("backendUrl").value.trim() || "http://127.0.0.1:8765").replace(/\/+$/, "");
  chrome.tabs.create({ url: `${backendUrl}/console` });
});

document.getElementById("clearProbesBtn").addEventListener("click", () => {
  chrome.storage.local.set({ probeLogs: [] }, render);
});

document.getElementById("scanNowBtn").addEventListener("click", async () => {
  setMsg("actionMsg", "正在扫描抖音私信并上传转码…", "#38bdf8");
  try {
    const resp = await chrome.runtime.sendMessage({ action: "scan_all_now" });
    if (!resp?.ok) {
      setMsg("actionMsg", resp?.error || "扫描未完成", "#f87171");
    } else if (resp.skipped) {
      setMsg("actionMsg", "后台正在扫描，请稍候查看下方日志", "#38bdf8");
    } else {
      setMsg("actionMsg", `完成！发现 ${resp.stickersFound} 张，新入库 ${resp.ingestedNow} 张`, "#4ade80");
    }
  } catch (err) {
    setMsg("actionMsg", "扫描报错：" + String(err?.message || err), "#f87171");
  }
  render();
});

render();
