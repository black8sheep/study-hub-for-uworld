(() => {
  const SET_KEY = "studyhub_last_set";
  const CFG_KEY = "studyhub_bridge_cfg";

  const el = (id) => document.getElementById(id);
  const connStatus = el("connStatus");
  const connText = el("connText");
  const qidSummary = el("qidSummary");
  const filterToggle = el("filterToggle");
  const allQidsBtn = el("allQidsBtn");
  const incQidsBtn = el("incQidsBtn");
  const qidsInput = el("qidsInput");
  const setName = el("setName");
  const actionSelect = el("actionSelect");
  const stepSelect = el("stepSelect");
  const directOpts = el("directOpts");
  const modeSelect = el("modeSelect");
  const dueWrap = el("dueWrap");
  const dueDays = el("dueDays");
  const unsuspendChk = el("unsuspendChk");
  const matchPreview = el("matchPreview");
  const sendBtn = el("sendBtn");
  const feedback = el("feedback");
  const portInput = el("portInput");
  const tokenInput = el("tokenInput");

  let captured = { qids: [], incorrectQids: [], testId: "", step: "all" };
  let activeSubset = "all";
  let ankiOnline = false;
  let previewTimer = null;

  function parseQids(raw) {
    const out = [];
    const seen = new Set();
    const matches = String(raw || "").match(/\b\d{3,7}\b/g) || [];
    for (const q of matches) {
      if (!seen.has(q)) {
        seen.add(q);
        out.push(q);
      }
      if (out.length >= 200) break;
    }
    return out;
  }

  function baseUrl() {
    const port = Math.min(65535, Math.max(1024, parseInt(portInput.value, 10) || 47683));
    return `http://127.0.0.1:${port}`;
  }

  function headers() {
    const h = {
      "Content-Type": "application/json",
      "X-StudyHub-Bridge": "1",
    };
    const tok = (tokenInput.value || "").trim();
    if (tok) h["X-StudyHub-Token"] = tok;
    return h;
  }

  function showFeedback(text, isErr = false) {
    feedback.textContent = text;
    feedback.classList.remove("hidden", "ok", "err");
    feedback.classList.add(isErr ? "err" : "ok");
  }

  function saveCfg() {
    chrome.storage.local.set({
      [CFG_KEY]: {
        port: parseInt(portInput.value, 10) || 47683,
        token: (tokenInput.value || "").trim(),
        action: actionSelect.value,
        mode: modeSelect.value,
        dueDays: parseInt(dueDays.value, 10) || 0,
        unsuspend: Boolean(unsuspendChk.checked),
      },
    });
  }

  function syncModeUi() {
    const isDirect = actionSelect.value === "review_now";
    directOpts.classList.toggle("hidden", !isDirect);
    dueWrap.classList.toggle("hidden", modeSelect.value !== "set_due_date");
    sendBtn.textContent = isDirect ? "Convert in Anki Now" : "Send to Anki";
  }

  function renderCaptured() {
    const allCount = (captured.qids || []).length;
    const incCount = (captured.incorrectQids || []).length;

    if (allCount > 0) {
      const label = captured.testName
        ? `Test ${captured.testName}`
        : (captured.testId ? `Block #${captured.testId}` : "Saved UWorld set");
      const filterNote = captured.filterLabel && captured.filterLabel.toLowerCase() !== "all"
        ? ` · Show: ${captured.filterLabel}`
        : "";
      qidSummary.textContent = incCount > 0
        ? `${label}: ${allCount} QIDs (${incCount} incorrect)${filterNote}`
        : `${label}: ${allCount} QIDs captured${filterNote}`;
      if (!setName.value && (captured.testName || captured.testId)) {
        setName.value = captured.testName ? `Test ${captured.testName}` : `Block ${captured.testId}`;
      }
    } else {
      qidSummary.textContent = "Open a finished UWorld block or test tab to capture Question IDs.";
    }

    if (allCount > 0 && incCount > 0) {
      filterToggle.classList.remove("hidden");
      allQidsBtn.textContent = `All (${allCount})`;
      incQidsBtn.textContent = `Incorrect (${incCount})`;
      allQidsBtn.classList.toggle("active", activeSubset === "all");
      incQidsBtn.classList.toggle("active", activeSubset === "incorrect");
    } else {
      filterToggle.classList.add("hidden");
    }

    const list = activeSubset === "incorrect" && incCount > 0 ? captured.incorrectQids : captured.qids;
    qidsInput.value = (list || []).join(", ");
    schedulePreview();
  }

  async function pingAnki() {
    try {
      const res = await fetch(`${baseUrl()}/ping`, { method: "GET", headers: headers() });
      const data = await res.json();
      if (res.ok && data.ok) {
        ankiOnline = true;
        connStatus.classList.remove("offline");
        connStatus.classList.add("online");
        connText.textContent = `Connected to Anki (${data.version || "ready"})`;
      } else {
        throw new Error(data.error || "Unauthorized");
      }
    } catch (err) {
      ankiOnline = false;
      connStatus.classList.remove("online");
      connStatus.classList.add("offline");
      connText.textContent = err && String(err.message).includes("Unauthorized")
        ? "Check pairing token"
        : "Open Anki to connect";
    }
    updateSendEnabled();
  }

  function updateSendEnabled() {
    const qids = parseQids(qidsInput.value);
    sendBtn.disabled = !ankiOnline || qids.length === 0;
  }

  function schedulePreview() {
    updateSendEnabled();
    clearTimeout(previewTimer);
    previewTimer = setTimeout(runPreview, 220);
  }

  async function runPreview() {
    const qids = parseQids(qidsInput.value);
    if (qids.length === 0) {
      matchPreview.textContent = "Waiting for Question IDs…";
      return;
    }
    if (!ankiOnline) {
      matchPreview.textContent = `${qids.length} QID(s) ready — open Anki to see matching card counts.`;
      return;
    }
    try {
      const res = await fetch(`${baseUrl()}/preview`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ qids, step: stepSelect.value, card_scope: "all" }),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        matchPreview.textContent = `${qids.length} QID(s) ready (preview unavailable).`;
        return;
      }
      const susp = data.suspended_cards ? ` · ${data.suspended_cards} suspended` : "";
      matchPreview.textContent = `${qids.length} QID(s) → ${data.matching_cards} matching Anki card(s)${susp}`;
    } catch (_e) {
      matchPreview.textContent = `${qids.length} QID(s) ready.`;
    }
  }

  async function scanActiveTab() {
    try {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (!tab || !tab.id) return;
      await chrome.tabs.sendMessage(tab.id, { type: "SCAN_NOW" });
    } catch (_e) {
      // Tab is not a UWorld page or hasn't loaded content.js yet.
    }
    const stored = await chrome.storage.local.get(SET_KEY);
    if (stored[SET_KEY]) {
      captured = stored[SET_KEY];
      if (captured.step) stepSelect.value = captured.step;
      renderCaptured();
    }
  }

  async function sendToAnki() {
    const qids = parseQids(qidsInput.value);
    if (qids.length === 0) return;
    feedback.classList.add("hidden");
    sendBtn.disabled = true;

    const payload = {
      qids,
      incorrect_qids: captured.incorrectQids || [],
      set_name: (setName.value || "").trim(),
      step: stepSelect.value,
      action: actionSelect.value,
    };
    if (actionSelect.value === "review_now") {
      payload.mode = modeSelect.value;
      payload.due_days = Math.max(0, Math.min(365, parseInt(dueDays.value, 10) || 0));
      payload.unsuspend = Boolean(unsuspendChk.checked);
    }

    try {
      const res = await fetch(`${baseUrl()}/import-set`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        showFeedback(data.message || "Sent to Anki!");
      } else {
        showFeedback(data.error || "Could not send set to Anki.", true);
      }
    } catch (_err) {
      showFeedback("Could not reach Anki. Make sure Anki is open and UHub Bridge is enabled.", true);
    } finally {
      updateSendEnabled();
    }
  }

  // Event bindings
  allQidsBtn.addEventListener("click", () => {
    activeSubset = "all";
    renderCaptured();
  });
  incQidsBtn.addEventListener("click", () => {
    activeSubset = "incorrect";
    renderCaptured();
  });
  qidsInput.addEventListener("input", schedulePreview);
  stepSelect.addEventListener("change", schedulePreview);
  actionSelect.addEventListener("change", () => { syncModeUi(); saveCfg(); });
  modeSelect.addEventListener("change", () => { syncModeUi(); saveCfg(); });
  dueDays.addEventListener("change", saveCfg);
  unsuspendChk.addEventListener("change", saveCfg);
  portInput.addEventListener("change", () => { saveCfg(); pingAnki(); });
  tokenInput.addEventListener("change", () => { saveCfg(); pingAnki(); });
  el("scanBtn").addEventListener("click", scanActiveTab);
  el("clearBtn").addEventListener("click", async () => {
    captured = { qids: [], incorrectQids: [], testId: "", step: "all" };
    activeSubset = "all";
    setName.value = "";
    await chrome.storage.local.remove(SET_KEY);
    renderCaptured();
  });
  sendBtn.addEventListener("click", sendToAnki);

  // Boot
  chrome.storage.local.get([SET_KEY, CFG_KEY], async (res) => {
    const cfg = res[CFG_KEY] || {};
    if (cfg.port) portInput.value = String(cfg.port);
    if (cfg.token) tokenInput.value = String(cfg.token);
    if (cfg.action) actionSelect.value = String(cfg.action);
    if (cfg.mode) modeSelect.value = String(cfg.mode);
    if (typeof cfg.dueDays === "number") dueDays.value = String(cfg.dueDays);
    if (typeof cfg.unsuspend === "boolean") unsuspendChk.checked = cfg.unsuspend;
    syncModeUi();

    if (res[SET_KEY]) {
      captured = res[SET_KEY];
      if (captured.step) stepSelect.value = captured.step;
    }
    renderCaptured();
    await pingAnki();
    scanActiveTab();
  });
})();
