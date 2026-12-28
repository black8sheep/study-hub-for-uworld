/* Read-only UWorld Question ID detector for UHub Anki Bridge.
 * Verified live against apps.uworld.com/courseapp/.../performance/test/results/...
 * Reads ONLY numeric Question IDs, optional correctness boolean, and optional test ID/name.
 * Never reads, copies, or stores question stems, answer choices, explanations, or images.
 */
(() => {
  if (!/(^|\.)uworld\.com$/i.test(location.hostname)) return;
  if (window.__studyHubBridgeContentLoaded) return;
  window.__studyHubBridgeContentLoaded = true;

  const STORAGE_KEY = "studyhub_last_set";
  let lastSignature = "";

  function extractPageQids() {
  const path = (location.pathname || "").toLowerCase();
  const href = (location.href || "").toLowerCase();
  const onTestPage = /\/testinterface(\/|$|\?)/.test(path) || href.includes("/testinterface/");
  const onResultsPage =
    !onTestPage &&
    /(\/performance\/test\/results|\/testresults|\/testreview|\/reviewtest|\/previoustests|\/results(\/|$|\?))/.test(
      path + " " + href
    );
  const onAnalysisPage = !onTestPage && /\/performance\/test\/analysis/.test(path + " " + href);

  // Live UWorld URL format: /courseapp/usmle/v73/en-US/performance/test/results/<courseId>/<testId>/<testName>
  let testId = "";
  let testName = "";
  const perfMatch = (location.pathname || "").match(
    /\/performance\/test\/(?:results|analysis)\/\d+\/(\d+)(?:\/([^/?#]+))?/i
  );
  if (perfMatch) {
    testId = perfMatch[1] || "";
    testName = perfMatch[2] ? decodeURIComponent(perfMatch[2]).trim() : "";
  } else {
    const idMatch = href.match(/(?:testresults|testinterface|testanalysis|testreview|results)\/(\d{4,12})/);
    if (idMatch) testId = idMatch[1];
  }

  // Detect active exam step (e.g. "STEP 2 CK QBank" in button.mat-menu-trigger).
  let step = "";
  const triggerText = Array.from(
    document.querySelectorAll('button.mat-menu-trigger, [role="button"].mat-menu-trigger')
  )
    .map((b) => b.innerText || b.textContent || "")
    .join(" ");
  const bodyHead = document.body ? (document.body.innerText || "").slice(0, 1200) : "";
  const stepMatch =
    (triggerText + " " + bodyHead).match(/\bstep\s*([123])\b/i) || href.match(/\bstep\s*([123])\b/i);
  if (stepMatch) step = "step" + stepMatch[1];

  const qids = [];
  const seen = new Set();
  const incorrectQids = [];
  const seenIncorrect = new Set();

  function addQid(raw, isIncorrect) {
    const m = String(raw || "").match(/\b(\d{3,7})\b/);
    if (!m) return;
    const q = m[1];
    if (!seen.has(q)) {
      seen.add(q);
      qids.push(q);
    }
    if (isIncorrect && !seenIncorrect.has(q)) {
      seenIncorrect.add(q);
      incorrectQids.push(q);
    }
  }

  function rowIsIncorrect(rowEl) {
    // Verified live UWorld Test Results flag column:
    //   <div aria-label="Answer status: Incorrect"><i class="fal fa-lg fa-times"></i></div>
    //   <div aria-label="Answer status: Correct"><i class="far fa-lg fa-check"></i></div>
    if (
      rowEl.querySelector(
        '[aria-label*="Answer status: Incorrect" i], [aria-label*="Answer status: Omitted" i]'
      )
    ) {
      return true;
    }
    if (rowEl.querySelector('[aria-label*="Answer status: Correct" i]')) {
      return false;
    }
    if (
      rowEl.querySelector(
        "td.mat-column-flag i.fa-times, td.mat-column-flag i.fa-xmark, td.mat-column-flag i.fa-close"
      )
    ) {
      return true;
    }
    if (
      rowEl.querySelector(
        '[class*="incorrect" i], [class*="wrong" i], [aria-label*="incorrect" i], [title*="incorrect" i]'
      )
    ) {
      return true;
    }
    const txt = (rowEl.innerText || rowEl.textContent || "").toLowerCase();
    return /\b(incorrect|wrong)\b/.test(txt);
  }

  // 1. Verified live UWorld Test Results table: tr.mat-row -> td.mat-column-id ("1 - 106811") + td.mat-column-flag.
  const idCells = Array.from(
    document.querySelectorAll("tr.mat-row td.mat-column-id, tr.cdk-row td.cdk-column-id")
  );
  for (const cell of idCells) {
    const cellTxt = (cell.innerText || cell.textContent || "").replace(/\s+/g, " ").trim();
    const dashMatch = cellTxt.match(/[-\u2013]\s*(\d{3,7})\s*$/);
    const plainMatch = cellTxt.match(/^(\d{3,7})$/);
    const qid = dashMatch ? dashMatch[1] : plainMatch ? plainMatch[1] : "";
    if (!qid) continue;
    const row = cell.closest("tr.mat-row, tr.cdk-row, tr");
    addQid(qid, row ? rowIsIncorrect(row) : false);
  }

  // 2. Verified live Question List modal fallback: div[automationid="div-dialog-questionlist-content"].
  if (qids.length === 0) {
    const qlModal = document.querySelector('div[automationid="div-dialog-questionlist-content"]');
    if (qlModal) {
      const hits = (qlModal.innerText || qlModal.textContent || "").match(/\b\d{3,7}\b/g) || [];
      for (const h of hits) addQid(h, false);
    }
  }

  // 3. Generic data-qid / automationid / class attributes.
  if (qids.length === 0) {
    const qidNodes = document.querySelectorAll(
      '[data-qid], [data-question-id], [automationid*="qid" i], [automationid*="questionid" i], [class*="qid" i], [class*="question-id" i], [class*="questionid" i]'
    );
    for (const el of qidNodes) {
      const attr = el.getAttribute("data-qid") || el.getAttribute("data-question-id") || "";
      const raw = attr || el.textContent || "";
      const m = String(raw).trim().match(/^(?:q(?:uestion)?\s*id\s*[:#]?\s*)?(\d{3,7})$/i);
      if (!m) continue;
      const row = el.closest('tr, mat-row, [role="row"]');
      addQid(m[1], row ? rowIsIncorrect(row) : false);
    }
  }

  // 4. Generic table column labeled "ID" / "QId" / "Question ID".
  if (qids.length === 0) {
    const tables = document.querySelectorAll('table, mat-table, [role="table"], [role="grid"]');
    for (const tbl of tables) {
      const headerCells = Array.from(
        tbl.querySelectorAll('thead th, thead td, th.mat-header-cell, mat-header-cell, [role="columnheader"]')
      );
      let qidCol = -1;
      headerCells.forEach((cell, idx) => {
        const label = (cell.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
        if (/^(id|q(?:uestion)?\s*id|qid)$/.test(label)) qidCol = idx;
      });
      if (qidCol < 0) continue;
      const rows = Array.from(tbl.querySelectorAll('tbody tr, mat-row, [role="row"]'));
      for (const row of rows) {
        const cells = Array.from(row.querySelectorAll('td, mat-cell, [role="cell"]'));
        if (cells.length <= qidCol) continue;
        const cellTxt = (cells[qidCol].textContent || "").replace(/\s+/g, " ").trim();
        const dashMatch = cellTxt.match(/[-\u2013]\s*(\d{3,7})\s*$/);
        const plainMatch = cellTxt.match(/^(\d{3,7})$/);
        const qid = dashMatch ? dashMatch[1] : plainMatch ? plainMatch[1] : "";
        if (qid) addQid(qid, rowIsIncorrect(row));
      }
    }
  }

  // 5. Fallback on test player header ("Question Id: 15864").
  if (onTestPage && qids.length === 0) {
    const headerNodes = Array.from(
      document.querySelectorAll(
        "header, nav, .test-header, .header-bar, .top-bar, .question-header, .item-info, [class*='header' i]"
      )
    ).slice(0, 12);
    const headerTxt =
      headerNodes.map((n) => n.innerText || n.textContent || "").join("\n") + "\n" + bodyHead;
    const m =
      headerTxt.match(/question\s*id\s*[:#]?\s*(\d{3,7})/i) ||
      headerTxt.match(/\bqid\s*[:#]?\s*(\d{3,7})/i);
    if (m) addQid(m[1], false);
  }

  // Detect if Show: dropdown is narrowing visible rows (e.g. "Incorrect" instead of "All").
  let filterLabel = "";
  const showSel = document.querySelector('mat-select[aria-label="Show"], [aria-label="Show"]');
  if (showSel) filterLabel = (showSel.innerText || showSel.textContent || "").replace(/\s+/g, " ").trim();

    return {
      onTestPage,
      onResultsPage,
      onAnalysisPage,
      testId,
      testName,
      step: step || "all",
      filterLabel,
      qids,
      incorrectQids,
      updatedAt: Date.now(),
    };
  }

  async function saveCaptured(data) {
    if (!data.qids.length) return;
    const sig = data.testId + "|" + data.onResultsPage + "|" + data.filterLabel + "|" + data.qids.join(",");
    if (sig === lastSignature) return;
    lastSignature = sig;

    try {
      const stored = await chrome.storage.local.get(STORAGE_KEY);
      const prev = stored[STORAGE_KEY] || { qids: [], incorrectQids: [], testId: "", testName: "", step: "all" };

      let mergedQids = data.qids;
      let mergedIncorrect = data.incorrectQids;
      const testId = data.testId || prev.testId || "";
      const testName = data.testName || prev.testName || "";
      const source = data.onResultsPage ? "results" : "live_test";

      // While taking a test item-by-item, accumulate unique QIDs for the same block.
      if (data.onTestPage && !data.onResultsPage && (!data.testId || data.testId === prev.testId)) {
        const set = new Set(prev.qids || []);
        for (const q of data.qids) set.add(q);
        mergedQids = Array.from(set).slice(0, 200);
        mergedIncorrect = prev.incorrectQids || [];
      }

      await chrome.storage.local.set({
        [STORAGE_KEY]: {
          testId,
          testName,
          step: data.step || prev.step || "all",
          qids: mergedQids,
          incorrectQids: mergedIncorrect,
          filterLabel: data.filterLabel || "",
          source,
          updatedAt: Date.now(),
        },
      });
    } catch (_err) {
      // Ignore extension reload/context invalidation errors quietly.
    }
  }

  function scan() {
    const info = extractPageQids();
    if (info.qids.length > 0) saveCaptured(info);
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg && msg.type === "SCAN_NOW") {
      const info = extractPageQids();
      if (info.qids.length > 0) saveCaptured(info);
      sendResponse(info);
      return true;
    }
    return false;
  });

  setTimeout(scan, 700);
  setInterval(scan, 2500);
  window.addEventListener("popstate", () => setTimeout(scan, 500));
  window.addEventListener("hashchange", () => setTimeout(scan, 500));
})();
