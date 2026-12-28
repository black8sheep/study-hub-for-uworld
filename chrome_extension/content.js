/* Read-only UWorld Question ID detector for UHub Anki Bridge.
 * Reads ONLY numeric Question IDs, optional correctness boolean, and optional test ID.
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
      /(testresults|testanalysis|testreview|reviewtest|previoustests|\/results(\/|$|\?)|\/analysis(\/|$|\?)|\/performance(\/|$|\?))/.test(
        path + " " + href
      );

    const idMatch = href.match(/(?:testresults|testinterface|testanalysis|testreview|results)\/(\d{4,12})/);
    const testId = idMatch ? idMatch[1] : "";

    const bodyHead = document.body ? (document.body.innerText || "").slice(0, 1200) : "";
    const stepMatch = bodyHead.match(/\bstep\s*([123])\b/i) || href.match(/\bstep\s*([123])\b/i);
    const step = stepMatch ? "step" + stepMatch[1] : "all";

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
      const txt = (rowEl.innerText || rowEl.textContent || "").toLowerCase();
      if (/\b(incorrect|wrong)\b/.test(txt)) return true;
      return Boolean(
        rowEl.querySelector(
          '[class*="incorrect" i], [class*="wrong" i], [aria-label*="incorrect" i], [title*="incorrect" i], .fa-times, .fa-xmark, .fa-close'
        )
      );
    }

    // 1. Explicit QID attributes/cells.
    const qidNodes = document.querySelectorAll(
      '[data-qid], [data-question-id], [automationid*="qid" i], [automationid*="questionid" i], [class*="qid" i], [class*="question-id" i], [class*="questionid" i]'
    );
    for (const el of qidNodes) {
      const attr = el.getAttribute("data-qid") || el.getAttribute("data-question-id") || "";
      const raw = attr || (el.textContent || "");
      const m = String(raw).trim().match(/^(?:q(?:uestion)?\s*id\s*[:#]?\s*)?(\d{3,7})$/i);
      if (!m) continue;
      const row = el.closest("tr, mat-row, [role='row']");
      addQid(m[1], row ? rowIsIncorrect(row) : false);
    }

    // 2. Structured table columns labeled "QId" / "Question ID".
    const tables = document.querySelectorAll('table, mat-table, [role="table"], [role="grid"]');
    for (const tbl of tables) {
      const headerCells = Array.from(tbl.querySelectorAll('thead th, thead td, mat-header-cell, [role="columnheader"]'));
      let qidCol = -1;
      headerCells.forEach((cell, idx) => {
        const label = (cell.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
        if (/^(q(?:uestion)?\s*id|qid)$/.test(label)) qidCol = idx;
      });
      if (qidCol < 0) continue;
      const rows = Array.from(tbl.querySelectorAll('tbody tr, mat-row, [role="row"]'));
      for (const row of rows) {
        const cells = Array.from(row.querySelectorAll('td, mat-cell, [role="cell"]'));
        if (cells.length <= qidCol) continue;
        const cellTxt = (cells[qidCol].textContent || "").trim();
        if (/^\d{3,7}$/.test(cellTxt)) addQid(cellTxt, rowIsIncorrect(row));
      }
    }

    // 3. Fallback: explicit "Question Id: 15864" / "QID: 15864" patterns inside rows or test player header.
    if (onResultsPage && qids.length === 0) {
      const rows = Array.from(document.querySelectorAll('tr, mat-row, [role="row"], li, .question-row, .result-row')).slice(0, 200);
      for (const row of rows) {
        const txt = row.innerText || row.textContent || "";
        const hits = txt.match(/(?:question\s*id|qid)\s*[:#]?\s*(\d{3,7})/ig) || [];
        if (hits.length > 0) {
          const bad = rowIsIncorrect(row);
          for (const h of hits) addQid(h, bad);
        }
      }
    }

    if (onTestPage && qids.length === 0) {
      const headerNodes = Array.from(
        document.querySelectorAll("header, nav, .test-header, .header-bar, .top-bar, .question-header, .item-info, [class*='header' i]")
      ).slice(0, 12);
      const headerTxt = headerNodes.map((n) => n.innerText || n.textContent || "").join("\n") + "\n" + bodyHead;
      const m = headerTxt.match(/question\s*id\s*[:#]?\s*(\d{3,7})/i) || headerTxt.match(/\bqid\s*[:#]?\s*(\d{3,7})/i);
      if (m) addQid(m[1], false);
    }

    return {
      onTestPage,
      onResultsPage,
      testId,
      step,
      qids,
      incorrectQids,
      updatedAt: Date.now(),
    };
  }

  async function saveCaptured(data) {
    if (!data.qids.length) return;
    const sig = `${data.testId}|${data.onResultsPage}|${data.qids.join(",")}|${data.incorrectQids.join(",")}`;
    if (sig === lastSignature) return;
    lastSignature = sig;

    try {
      const stored = await chrome.storage.local.get(STORAGE_KEY);
      const prev = stored[STORAGE_KEY] || { qids: [], incorrectQids: [], testId: "", step: "all" };

      let mergedQids = data.qids;
      let mergedIncorrect = data.incorrectQids;
      let testId = data.testId || prev.testId || "";
      let source = data.onResultsPage ? "results" : "live_test";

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
          step: data.step || prev.step || "all",
          qids: mergedQids,
          incorrectQids: mergedIncorrect,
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

  // Passive scan on load, route changes, and gentle interval while on UWorld test/results pages.
  setTimeout(scan, 700);
  setInterval(scan, 2500);
  window.addEventListener("popstate", () => setTimeout(scan, 500));
  window.addEventListener("hashchange", () => setTimeout(scan, 500));
})();
