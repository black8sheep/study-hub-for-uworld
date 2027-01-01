"""JavaScript snippets injected into the embedded UWorld Medical Library browser.

All selectors are 100% version-agnostic (no hardcoded v40 / v73 / courseId values)
and verified against live UWorld DOM structure on www.uworld.com and apps.uworld.com.
"""

from __future__ import annotations

import json

COMPAT_SCRIPT_NAME = "uwlib_browser_compat"
AUTO_COLLAPSE_SCRIPT_NAME = "uwlib_auto_collapse_sidebars"


def build_card_selection_script(debounce_ms: int = 450) -> str:
    """Inject into Anki Reviewer cards to auto-search UWorld when text is highlighted."""
    delay = max(150, int(debounce_ms))
    return f"""
<script id="uwlib-card-select-script">
(() => {{
  if (window.__uwlibCardSelectBound) return;
  window.__uwlibCardSelectBound = true;

  let timer = null;
  let lastTerm = "";

  function isEditable(el) {{
    if (!el || el.nodeType !== 1) return false;
    const tag = (el.tagName || "").toLowerCase();
    return tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable;
  }}

  function handleSelection() {{
    clearTimeout(timer);
    timer = setTimeout(() => {{
      const sel = window.getSelection();
      if (!sel || sel.isCollapsed) {{
        lastTerm = "";
        return;
      }}
      if (isEditable(document.activeElement)) return;
      const text = (sel.toString() || "").replace(/\\s+/g, " ").trim();
      if (text.length < 2 || text.length > 80) return;
      if (text === lastTerm) return;
      lastTerm = text;
      if (typeof pycmd === "function") {{
        pycmd("uwlib_search:" + text);
      }}
    }}, {delay});
  }}

  document.addEventListener("mouseup", handleSelection, true);
  document.addEventListener("keyup", (ev) => {{
    if (ev.shiftKey) handleSelection();
  }}, true);
}})();
</script>
"""


def build_compat_script(ua: str) -> str:
    """Keep JS navigator UA/vendor consistent and prevent UWorld's unsupported-browser popup.

    Leaves navigator.userAgentData untouched on login origins (www.uworld.com) so HTTP
    Client Hints never mismatch during auth. On apps.uworld.com only, adds the "Google Chrome"
    brand using QtWebEngine's OWN real Chromium version (never hardcoded), ensures window.chrome
    exists, and auto-dismisses the specific "browser you are using is not supported" warning
    dialog if it still appears.
    """
    escaped_ua = ua.replace("\\", "\\\\").replace('"', '\\"')
    return f"""
(() => {{
  try {{
    Object.defineProperty(navigator, 'userAgent', {{
      get: () => "{escaped_ua}",
      configurable: true,
    }});
    Object.defineProperty(navigator, 'vendor', {{
      get: () => "Google Inc.",
      configurable: true,
    }});
  }} catch (_e) {{}}

  // Keep auth/login origins (www.uworld.com) completely native to avoid Client Hint mismatches.
  if (!/(^|\\.)apps\\.uworld\\.com$/i.test(location.hostname)) return;

  try {{
    const nativeUad = navigator.userAgentData;
    if (nativeUad && Array.isArray(nativeUad.brands)) {{
      const hasChrome = nativeUad.brands.some((b) => b && b.brand === "Google Chrome");
      if (!hasChrome) {{
        const chromium = nativeUad.brands.find((b) => b && b.brand === "Chromium");
        const realMajor = chromium && chromium.version ? String(chromium.version) : "";
        if (realMajor) {{
          const brands = nativeUad.brands.concat([{{ brand: "Google Chrome", version: realMajor }}]);
          const proxyUad = {{
            brands,
            mobile: Boolean(nativeUad.mobile),
            platform: nativeUad.platform || "",
            async getHighEntropyValues(hints) {{
              const base = typeof nativeUad.getHighEntropyValues === "function"
                ? await nativeUad.getHighEntropyValues(hints)
                : {{}};
              const out = Object.assign({{}}, base);
              if (Array.isArray(out.brands) && !out.brands.some((b) => b && b.brand === "Google Chrome")) {{
                out.brands = out.brands.concat([{{ brand: "Google Chrome", version: realMajor }}]);
              }}
              if (Array.isArray(out.fullVersionList) && !out.fullVersionList.some((b) => b && b.brand === "Google Chrome")) {{
                const chFull = out.fullVersionList.find((b) => b && b.brand === "Chromium");
                out.fullVersionList = out.fullVersionList.concat([{{
                  brand: "Google Chrome",
                  version: chFull && chFull.version ? chFull.version : realMajor + ".0.0.0",
                }}]);
              }}
              return out;
            }},
            toJSON() {{
              return {{ brands, mobile: Boolean(nativeUad.mobile), platform: nativeUad.platform || "" }};
            }},
          }};
          Object.defineProperty(navigator, 'userAgentData', {{
            get: () => proxyUad,
            configurable: true,
          }});
        }}
      }}
    }}
  }} catch (_e) {{}}

  try {{
    if (typeof window.chrome === "undefined") {{
      Object.defineProperty(window, "chrome", {{
        value: {{ runtime: {{}}, app: {{}} }},
        configurable: true,
        writable: true,
      }});
    }}
  }} catch (_e) {{}}

  // Belt-and-suspenders: auto-dismiss ONLY UWorld's exact unsupported-browser warning modal.
  const PHRASE = "the browser you are using is not supported by our platform";
  let dismissed = false;
  let observer = null;
  function tryDismiss() {{
    if (dismissed) return true;
    const dialogs = document.querySelectorAll(
      '[role="dialog"], mat-dialog-container, .modal-dialog, .modal-content, .cdk-overlay-pane, .swal2-popup'
    );
    for (const dlg of dialogs) {{
      const text = (dlg.innerText || dlg.textContent || "").toLowerCase();
      if (!text.includes(PHRASE)) continue;
      const buttons = dlg.querySelectorAll("button, [role='button']");
      for (const btn of buttons) {{
        const label = (btn.innerText || btn.textContent || "").trim().toLowerCase();
        if (label === "ok" || label === "close" || label === "got it") {{
          dismissed = true;
          btn.click();
          if (observer) {{ observer.disconnect(); observer = null; }}
          return true;
        }}
      }}
    }}
    return false;
  }}
  if (!tryDismiss()) {{
    const startObs = () => {{
      if (dismissed || !document.documentElement) return;
      observer = new MutationObserver(() => {{ tryDismiss(); }});
      observer.observe(document.documentElement, {{ childList: true, subtree: true }});
      setTimeout(() => {{
        if (observer) {{ observer.disconnect(); observer = null; }}
      }}, 30000);
    }};
    if (document.documentElement) startObs();
    else document.addEventListener("DOMContentLoaded", startObs, {{ once: true }});
  }}
}})();
"""


def build_auto_open_library_script(study_exam: str = "") -> str:
    """From Subscriptions -> Launch QBank, then click 'Medical Library' in the courseapp sidebar."""
    exam_json = json.dumps((study_exam or "").strip().lower())
    return (
        f"(() => {{\n"
        f"  const STUDY_EXAM = {exam_json};\n"
        + r"""
  if (!/(^|\.)uworld\.com$/i.test(location.hostname)) return { ok: false, reason: "wrong_origin" };
  if (window.__uwlibLibraryOpenedOnce) return { ok: true, alreadyOpened: true };

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function hasVisiblePasswordInput() {
    return Array.from(document.querySelectorAll('input[type="password"]')).some(isVisible);
  }

  function isAlreadyInLibrary() {
    const url = (location.pathname + " " + location.search + " " + location.hash).toLowerCase();
    return /\/articleslibrary(\/|$|\?)/.test(url);
  }

  function findSubscriptionsLaunchButton() {
    const stepRe =
      STUDY_EXAM === "step1"
        ? /\bstep\s*1\b/i
        : STUDY_EXAM === "step2"
          ? /\bstep\s*2\b/i
          : STUDY_EXAM === "step3"
            ? /\bstep\s*3\b/i
            : /\bstep\s*[123]\b/i;

    // Verified structure: .course-details-row -> .course-name + button.btn-primary.btn-dashboard ("Launch")
    const rows = Array.from(document.querySelectorAll(".course-details-row, .course-details-container"));
    for (const row of rows) {
      if (!isVisible(row)) continue;
      const nameEl = row.querySelector(".course-name") || row;
      const nameText = (nameEl.textContent || "").replace(/\s+/g, " ");
      if (!stepRe.test(nameText) || !/qbank/i.test(nameText)) continue;
      const btn = Array.from(row.querySelectorAll("button.btn-primary, button")).find((b) => {
        if (!isVisible(b) || b.disabled) return false;
        return (b.textContent || "").trim().toLowerCase() === "launch";
      });
      if (btn) return btn;
    }
    return null;
  }

  function findSidebarMedicalLibraryLink() {
    // Verified structure: mat-list-item.nav-row a containing <span>Medical Library</span>
    const items = Array.from(document.querySelectorAll("mat-list-item.nav-row a, mat-list-item a"));
    for (const el of items) {
      if (!isVisible(el)) continue;
      const txt = (el.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
      if (txt === "medical library") return el;
    }
    return null;
  }

  function attempt() {
    if (window.__uwlibLibraryOpenedOnce) return true;
    if (hasVisiblePasswordInput()) return false;
    if (isAlreadyInLibrary()) {
      window.__uwlibLibraryOpenedOnce = true;
      return true;
    }

    const urlLower = location.href.toLowerCase();
    // Step 1: On Subscriptions portal (.../subscriptions), launch the learner's QBank.
    if (urlLower.includes("/subscriptions")) {
      if (window.__uwlibLaunchedQBank) return false;
      const launchBtn = findSubscriptionsLaunchButton();
      if (launchBtn) {
        window.__uwlibLaunchedQBank = true;
        launchBtn.click();
        return false; // Wait for courseapp to load so we can click Medical Library.
      }
      return false;
    }

    // Step 2: Inside apps.uworld.com courseapp, open the outer sidebar if needed and click Medical Library.
    if (location.hostname.toLowerCase() === "apps.uworld.com") {
      const libLink = findSidebarMedicalLibraryLink();
      if (libLink) {
        window.__uwlibLibraryOpenedOnce = true;
        libLink.click();
        for (const delay of [900, 2000]) {
          setTimeout(() => {
            if (isAlreadyInLibrary() && typeof window.__uwlibCollapseSidebars === "function") {
              window.__uwlibCollapseSidebars(false);
            }
          }, delay);
        }
        return true;
      }
      const toggleBtn = document.querySelector('a.toggle-btn[aria-label="Toggle navigation menu"]');
      if (toggleBtn && isVisible(toggleBtn) && !window.__uwlibExpandedOuterForLib) {
        window.__uwlibExpandedOuterForLib = true;
        toggleBtn.click();
      }
    }
    return false;
  }

  if (attempt()) return { ok: true, opened: true };
  for (const delay of [500, 1200, 2200, 3500]) {
    setTimeout(() => {
      if (!window.__uwlibLibraryOpenedOnce) attempt();
    }, delay);
  }
  return { ok: true, pending: true };
})();
"""
    )


def build_create_test_script(
    qids: list[str],
    step: str,
    test_mode: str = "tutor",
    timing_mode: str = "untimed",
    review_track: str = "keep",
    auto_generate: bool = True,
    qids_already_filled: bool = False,
    awaiting_confirmation: bool = False,
) -> str:
    """Single-tick version-agnostic state machine for UWorld's Create Test flow.

    Verified selectors:
    - Subscriptions: .course-details-row -> .course-name + button.btn-primary ("Launch")
    - Sidebar nav: a.toggle-btn[aria-label="Toggle navigation menu"], QBank (a[aria-haspopup="true"]),
      Create Test (a[href*="/createtest/"])
    - Create Test: mat-slide-toggle (Tutor/Timed), mat-radio-group.question-mode-radio-group ("Custom"),
      textarea.custom-question-area, button.custom-button ("GENERATE TEST")
    - Error recovery: detects UWorld's "Please remove the following questions in your test."
      modal, dismisses Ok, returns the exact rejected QIDs so Python retries with valid ones!
    """
    payload = json.dumps(
        {
            "qids": [q.strip() for q in qids if q.strip()],
            "qidsCsv": ",".join(q.strip() for q in qids if q.strip()),
            "step": step,
            "stepLabel": {"step1": "Step 1", "step2": "Step 2 CK", "step3": "Step 3"}.get(step, ""),
            "testMode": test_mode,
            "timingMode": timing_mode,
            "reviewTrack": review_track,
            "autoGenerate": bool(auto_generate),
            "qidsAlreadyFilled": bool(qids_already_filled),
            "awaitingConfirmation": bool(awaiting_confirmation),
        },
        ensure_ascii=False,
    )
    return (
        f"(() => {{\n"
        f"  const CFG = {payload};\n"
        + r"""
  if (location.protocol !== "https:" || !/(^|\.)uworld\.com$/i.test(location.hostname)) {
    return { ok: false, state: "blocked", detail: "Open UWorld first." };
  }
  if (!CFG.qids || CFG.qids.length === 0) {
    return { ok: false, state: "blocked", detail: "No missed QIDs." };
  }

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function hasVisiblePasswordInput() {
    return Array.from(document.querySelectorAll('input[type="password"]')).some(isVisible);
  }

  function clickSafely(el) {
    if (!el || !isVisible(el) || el.disabled) return false;
    try {
      el.click();
      return true;
    } catch (_e) {
      return false;
    }
  }

  function setNativeValue(input, val) {
    try {
      const proto = input.tagName === "TEXTAREA"
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(input, val);
      else input.value = val;
    } catch (_e) {
      input.value = val;
    }
    input.dispatchEvent(new Event("input", { bubbles: true, cancelable: true }));
    input.dispatchEvent(new Event("change", { bubbles: true, cancelable: true }));
    input.dispatchEvent(new Event("keyup", { bubbles: true }));
    input.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function findSubscriptionsLaunchButton() {
    const stepRe =
      CFG.step === "step1"
        ? /\bstep\s*1\b/i
        : CFG.step === "step2"
          ? /\bstep\s*2\b/i
          : /\bstep\s*3\b/i;

    const rows = Array.from(document.querySelectorAll(".course-details-row, .course-details-container"));
    for (const row of rows) {
      if (!isVisible(row)) continue;
      const nameEl = row.querySelector(".course-name") || row;
      const nameText = (nameEl.textContent || "").replace(/\s+/g, " ");
      if (!stepRe.test(nameText) || !/qbank/i.test(nameText)) continue;
      const btn = Array.from(row.querySelectorAll("button.btn-primary, button")).find((b) => {
        if (!isVisible(b) || b.disabled) return false;
        return (b.textContent || "").trim().toLowerCase() === "launch";
      });
      if (btn) return btn;
    }
    return null;
  }

  function findSlideToggle(labelText) {
    const target = labelText.toLowerCase();
    const toggles = Array.from(document.querySelectorAll("mat-slide-toggle"));
    for (const tog of toggles) {
      if (!isVisible(tog)) continue;
      const txt = (tog.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
      if (txt === target) return tog;
    }
    return null;
  }

  function applyReviewTrack() {
    if (!CFG.reviewTrack || CFG.reviewTrack === "keep") return;
    const wantRe =
      CFG.reviewTrack === "shelf_review"
        ? /\bshelf\s*review\b/i
        : CFG.reviewTrack === "step2_review"
          ? /\bstep\s*2\s*review\b/i
          : null;
    if (!wantRe) return;
    const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
    for (const tab of tabs) {
      if (!isVisible(tab)) continue;
      const txt = (tab.textContent || "").replace(/\s+/g, " ").trim();
      if (!wantRe.test(txt)) continue;
      const selected =
        tab.getAttribute("aria-selected") === "true" ||
        tab.classList.contains("mat-tab-label-active");
      if (!selected) clickSafely(tab);
      return;
    }
  }

  function applyModeOptions() {
    applyReviewTrack();
    // Verified Angular Material structure: mat-slide-toggle has .mat-checked when ON;
    // clicking label.mat-slide-toggle-label toggles it reliably.
    const tutorTog = findSlideToggle("Tutor");
    if (tutorTog) {
      const input = tutorTog.querySelector('input[role="switch"], input[type="checkbox"]');
      const isOn = tutorTog.classList.contains("mat-checked") || Boolean(input && input.checked);
      const clickTarget = tutorTog.querySelector("label.mat-slide-toggle-label") || input || tutorTog;
      if (CFG.testMode === "tutor" && !isOn) clickSafely(clickTarget);
      if (CFG.testMode === "regular" && isOn) clickSafely(clickTarget);
    }

    const timedTog = findSlideToggle("Timed");
    if (timedTog) {
      const input = timedTog.querySelector('input[role="switch"], input[type="checkbox"]');
      const isOn = timedTog.classList.contains("mat-checked") || Boolean(input && input.checked);
      const clickTarget = timedTog.querySelector("label.mat-slide-toggle-label") || input || timedTog;
      if (CFG.timingMode === "timed" && !isOn) clickSafely(clickTarget);
      if (CFG.timingMode === "untimed" && isOn) clickSafely(clickTarget);
    }
  }

  function findCustomRadioLabel() {
    const radios = Array.from(
      document.querySelectorAll("mat-radio-group.question-mode-radio-group mat-radio-button, mat-radio-button")
    );
    for (const radio of radios) {
      if (!isVisible(radio)) continue;
      const txt = (radio.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
      if (txt === "custom") {
        if (radio.classList.contains("mat-radio-checked")) return { alreadyChecked: true, el: null };
        return {
          alreadyChecked: false,
          el: radio.querySelector("label.mat-radio-label") || radio,
        };
      }
    }
    return { alreadyChecked: false, el: null };
  }

  function findQidTextarea() {
    const exact = document.querySelector("textarea.custom-question-area");
    if (exact && isVisible(exact) && !exact.disabled) return exact;
    const fallback = Array.from(document.querySelectorAll(".custom-question-div textarea")).find(isVisible);
    return fallback || null;
  }

  function findGenerateButton() {
    const exact = document.querySelector("button.custom-button");
    if (exact && isVisible(exact) && /generate\s*test/i.test(exact.textContent || "")) {
      return exact;
    }
    const buttons = Array.from(document.querySelectorAll("button"));
    for (const b of buttons) {
      if (!isVisible(b)) continue;
      if (/^\s*generate\s*test\s*$/i.test(b.textContent || "")) return b;
    }
    return null;
  }

  function findInvalidQidsDialog() {
    const dialogs = Array.from(
      document.querySelectorAll(
        'mat-dialog-container, [role="dialog"], .modal, .modal-dialog, .modal-content, .dialog-container, .cdk-overlay-pane, .swal2-popup'
      )
    );
    for (const dlg of dialogs) {
      if (!isVisible(dlg)) continue;
      const txt = (dlg.innerText || dlg.textContent || "").replace(/\s+/g, " ").trim();
      const isInvalidQidModal =
        /please remove (?:the following|these) questions|doesn['’]t belong to (?:the )?current section|does not belong to (?:the )?current section|not active or does not belong|following question\s*ids?\b.*(?:belong|invalid|active|deactivated|used|remove)/i.test(
          txt
        );
      if (!isInvalidQidModal) continue;

      let qidSegment = txt;
      const mBetween = txt.match(
        /following question\s*ids?[^0-9]*([0-9][0-9,\s;\u2013-]*?)(?=please remove|to generate|ok\b|$)/i
      );
      const mRemove = txt.match(/please remove the following questions[^0-9]*(.*)/i);
      if (mBetween && mBetween[1]) {
        qidSegment = mBetween[1];
      } else if (mRemove && mRemove[1]) {
        qidSegment = mRemove[1];
      }
      const matches = qidSegment.match(/(?<!\d)\d{3,7}(?!\d)/g) || [];
      const fallbackMatches = matches.length > 0 ? matches : txt.match(/(?<!\d)\d{3,7}(?!\d)/g) || [];
      const badQids = Array.from(new Set(fallbackMatches));
      const okBtn = Array.from(dlg.querySelectorAll("button, [role='button']")).find(
        (b) => isVisible(b) && /^\s*ok\s*$/i.test(b.textContent || "")
      );
      return { dialog: dlg, badQids, okBtn };
    }
    return null;
  }

  if (hasVisiblePasswordInput()) {
    return { ok: true, state: "waiting", detail: "Waiting for sign-in…" };
  }

  const urlLower = location.href.toLowerCase();

  // Always check if UWorld popped up the invalid/inactive QIDs error dialog and auto-recover!
  const invalidDlg = findInvalidQidsDialog();
  if (invalidDlg) {
    if (invalidDlg.okBtn) clickSafely(invalidDlg.okBtn);
    if (invalidDlg.badQids.length > 0) {
      return {
        ok: true,
        state: "invalid_qids",
        badQids: invalidDlg.badQids,
        detail: "Removing inactive QID(s): " + invalidDlg.badQids.join(", "),
      };
    }
  }

  // Stage 6: After clicking GENERATE TEST, wait briefly to confirm test launched vs error modal!
  if (CFG.awaitingConfirmation) {
    if (urlLower.includes("/testinterface/") || (!findQidTextarea() && !urlLower.includes("/createtest/"))) {
      return { ok: true, state: "filled_and_generated", count: CFG.qids.length };
    }
    return { ok: true, state: "confirming", detail: "Checking generated test…" };
  }

  // Stage 5: QIDs already filled on prior tick -> click GENERATE TEST once enabled!
  if (CFG.qidsAlreadyFilled) {
    if (CFG.autoGenerate) {
      const genBtn = findGenerateButton();
      if (genBtn) {
        const isDisabled = genBtn.disabled || genBtn.classList.contains("mat-button-disabled");
        if (!isDisabled && clickSafely(genBtn)) {
          return { ok: true, state: "clicked_generate", count: CFG.qids.length };
        }
        return { ok: true, state: "waiting", detail: "Waiting for Generate Test to enable…" };
      }
      if (!findQidTextarea()) {
        return { ok: true, state: "filled_and_generated", count: CFG.qids.length };
      }
      return { ok: true, state: "waiting", detail: "Looking for Generate Test button…" };
    }
    return { ok: true, state: "filled_paused", count: CFG.qids.length };
  }

  // Stage 1: On Subscriptions portal (.../subscriptions), click exact "Launch" button!
  if (urlLower.includes("/subscriptions")) {
    const launchBtn = findSubscriptionsLaunchButton();
    if (launchBtn && clickSafely(launchBtn)) {
      return { ok: true, state: "launching_qbank", detail: "Launching " + CFG.stepLabel + " QBank…" };
    }
    return { ok: true, state: "waiting", detail: "Looking for " + CFG.stepLabel + " QBank Launch button…" };
  }

  // Stage 4: Custom mode textarea visible -> set mode toggles + fill QIDs!
  const qidTextarea = findQidTextarea();
  if (qidTextarea) {
    applyModeOptions();
    qidTextarea.focus();
    setNativeValue(qidTextarea, CFG.qidsCsv);
    if (!CFG.autoGenerate) {
      return { ok: true, state: "filled_paused", count: CFG.qids.length };
    }
    return { ok: true, state: "filled_awaiting_generate", count: CFG.qids.length };
  }

  // Stage 3: On Create Test page (.../createtest/...), set Tutor/Timed & click Custom radio label!
  if (urlLower.includes("/createtest/")) {
    applyModeOptions();
    const custom = findCustomRadioLabel();
    if (!custom.alreadyChecked && custom.el && clickSafely(custom.el)) {
      return { ok: true, state: "opening_custom_mode", detail: "Selected Custom question mode…" };
    }
    return { ok: true, state: "waiting", detail: "Waiting for Custom Question ID input…" };
  }

  // Stage 2: Inside apps.uworld.com courseapp -> click Create Test (or expand QBank / open nav menu).
  const createLink = document.querySelector('mat-list-item.nav-row a[href*="/createtest/"]');
  if (createLink && isVisible(createLink) && clickSafely(createLink)) {
    return { ok: true, state: "opening_create_test", detail: "Opening Create Test…" };
  }

  const qbankLink = Array.from(document.querySelectorAll('mat-list-item.nav-row a[aria-haspopup="true"]')).find(
    (a) => isVisible(a) && (a.textContent || "").trim().toLowerCase() === "qbank"
  );
  if (qbankLink && qbankLink.getAttribute("aria-expanded") !== "true" && clickSafely(qbankLink)) {
    return { ok: true, state: "opening_create_test", detail: "Expanding QBank menu…" };
  }

  // If sidebar is collapsed (e.g. inside Medical Library), open the blue ≡ toggle button.
  const navToggle = document.querySelector('a.toggle-btn[aria-label="Toggle navigation menu"]');
  if (navToggle && isVisible(navToggle) && !qbankLink && clickSafely(navToggle)) {
    return { ok: true, state: "leaving_library", detail: "Opening sidebar to reach Create Test…" };
  }

  return { ok: true, state: "waiting", detail: "Waiting for QBank / Create Test page…" };
})();
"""
    )


def build_in_app_search_call(term: str) -> str:
    """Return JS snippet that invokes `window.__uwlibSearchLibrary(term)` safely."""
    term_json = json.dumps(term.strip(), ensure_ascii=False)
    return (
        f"typeof window.__uwlibSearchLibrary === 'function' "
        f"? window.__uwlibSearchLibrary({term_json}) "
        f": {{ ok: false, reason: 'script_missing' }}"
    )


def build_test_qid_detect_script() -> str:
    """Read-only snippet that detects the live Question ID inside UWorld's test player.

    Verified against live apps.uworld.com/courseapp/.../testinterface/... header text:
        "Item: 1 of 2"
        "Question Id: 15864"
    """
    return r"""
(() => {
  const href = (location.href || "").toLowerCase();
  const onTestPage = /\/testinterface(\/|$|\?)/.test(location.pathname.toLowerCase()) || href.includes("/testinterface/");
  if (!onTestPage) {
    return { onTestPage: false, qid: "", itemNum: null, itemTotal: null, step: "" };
  }

  // Prefer scanning the header/top bar first for speed and accuracy.
  const headerSelectors = "header, nav, .test-header, .header-bar, .top-bar, .question-header, .item-info, [class*='header' i]";
  let headerText = "";
  const headerNodes = Array.from(document.querySelectorAll(headerSelectors)).slice(0, 12);
  for (const el of headerNodes) {
    const t = el.innerText || el.textContent || "";
    if (t && t.length < 1500) headerText += "\n" + t;
  }

  const scan = (src) => {
    const qMatch = src.match(/question\s*id\s*[:#]?\s*(\d{3,7})/i) || src.match(/\bqid\s*[:#]?\s*(\d{3,7})/i);
    const iMatch = src.match(/item\s*[:#]?\s*(\d{1,3})\s*of\s*(\d{1,3})/i);
    const sMatch = src.match(/\bstep\s*([123])\b/i);
    return {
      qid: qMatch ? qMatch[1] : "",
      itemNum: iMatch ? parseInt(iMatch[1], 10) : null,
      itemTotal: iMatch ? parseInt(iMatch[2], 10) : null,
      step: sMatch ? "step" + sMatch[1] : "",
    };
  };

  let parsed = scan(headerText);
  if (!parsed.qid && document.body) {
    const bodyHead = (document.body.innerText || "").slice(0, 2500);
    const bodyParsed = scan(bodyHead);
    if (bodyParsed.qid) parsed.qid = bodyParsed.qid;
    if (parsed.itemNum === null) parsed.itemNum = bodyParsed.itemNum;
    if (parsed.itemTotal === null) parsed.itemTotal = bodyParsed.itemTotal;
    if (!parsed.step) parsed.step = bodyParsed.step;
  }

  return {
    onTestPage: true,
    qid: parsed.qid,
    itemNum: parsed.itemNum,
    itemTotal: parsed.itemTotal,
    step: parsed.step,
  };
})();
"""


def build_completed_set_detect_script() -> str:
    """Read-only snippet that extracts ONLY numeric Question IDs from a finished UWorld set page.

    Verified live against apps.uworld.com/courseapp/.../performance/test/results/<courseId>/<testId>/<testName>:
    - QID cell: td.mat-column-id ('1 - 106811')
    - Status cell: td.mat-column-flag [aria-label='Answer status: Incorrect' | 'Answer status: Correct']
    - Question List modal fallback: div[automationid='div-dialog-questionlist-content']
    Never reads question stems, answer choices, explanations, or images.
    """
    return r"""
(() => {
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
    onResultsPage,
    onAnalysisPage,
    onTestPage,
    testId,
    testName,
    step,
    filterLabel,
    qids,
    incorrectQids,
    qidCount: qids.length,
    incorrectCount: incorrectQids.length,
  };
})();
"""




def build_login_autofill_script(username: str, password: str) -> str:
    """Build a one-shot JS snippet to autofill UWorld's login form over HTTPS only."""
    user_json = json.dumps(username, ensure_ascii=False)
    pass_json = json.dumps(password, ensure_ascii=False)
    return (
        f"(() => {{\n"
        f"  const USER = {user_json};\n"
        f"  const PASS = {pass_json};\n"
        + r"""
  if (location.protocol !== "https:" || !/(^|\.)uworld\.com$/i.test(location.hostname)) {
    return { ok: false, reason: "wrong_origin" };
  }
  if (window.__uwlibLoginFilled) return { ok: true, alreadyFilled: true };

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function setNative(input, val) {
    try {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      if (setter) setter.call(input, val);
      else input.value = val;
    } catch (_e) {
      input.value = val;
    }
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    input.dispatchEvent(new Event("blur", { bubbles: true }));
  }

  function tryFill() {
    const pw = Array.from(document.querySelectorAll('input[type="password"]')).find(isVisible);
    if (!pw) return false;

    const form = pw.closest("form") || document;
    const candidates = Array.from(
      form.querySelectorAll('input[type="email"], input[type="text"], input:not([type])')
    ).filter(el => isVisible(el) && !el.disabled && !el.readOnly && el !== pw);

    const userInput =
      candidates.find(el => /email|user|login/i.test((el.name || "") + " " + (el.id || "") + " " + (el.placeholder || "") + " " + (el.getAttribute("aria-label") || ""))) ||
      candidates[0];

    if (!userInput) return false;

    if (!userInput.value) setNative(userInput, USER);
    if (!pw.value) setNative(pw, PASS);
    window.__uwlibLoginFilled = true;
    return true;
  }

  if (tryFill()) return { ok: true, filled: true };
  for (const delay of [300, 900, 1800]) {
    setTimeout(() => {
      if (!window.__uwlibLoginFilled) tryFill();
    }, delay);
  }
  return { ok: true, pending: true };
})();
"""
    )


def build_auto_collapse_script(enabled: bool = True, hide_figures: bool = True) -> str:
    """Auto-collapse Medical Library left navigator, collapse FIGURES/TABLES natively, and wire live search.

    Verified live selectors on apps.uworld.com/courseapp/.../articleslibrary/...:
    - Outer courseapp sidebar: a.toggle-btn[aria-label="Toggle navigation menu"]
    - Left Navigator toggle: button[automationid="btn-articles-articlessearch-menu"],
      button.articles-library-left-nav-toggle (open when div.articles-list is visible / left > 90px)
    - Right FIGURES/TABLES gallery separator & native toggle:
      div[automationid="div-articles-articlecontent-article-content-separator"] (adds .right-side-collapsed when closed)
      div[automationid="div-articles-articlecontent-right-side-collapsed"] (div.expand-collapse-icon)
      i[automationid="i-articles-articlecontent-expand-collapse-icon"] (fa-angle-right when open, fa-angle-left when collapsed)
    - Search input: input[automationid="txt-articles-articlessearch-search-text"]
    """
    enabled_js = "true" if enabled else "false"
    hide_fig_js = "true" if hide_figures else "false"
    return (
        f"(() => {{\n"
        f"  const AUTO_ENABLED = {enabled_js};\n"
        f"  const AUTO_HIDE_FIGURES = {hide_fig_js};\n"
        + r"""
  if (!/(^|\.)uworld\.com$/i.test(location.hostname)) return;

  const STATE = window.__uwlibCollapseState || {
    lastRoute: "",
    wasInLibrary: false,
    outerAttempted: false,
    innerAttempted: false,
    galleryAttempted: false,
    readyChecks: 0,
    busyUntil: 0,
    seqRetries: 0,
    waitingForLoad: false,
    watchTimer: null,
    watchStart: 0,
    seqTimer: null,
    hooked: false,
  };
  STATE.lastClosed = STATE.lastClosed || {};  // What the toolbar button should reopen.
  window.__uwlibCollapseState = STATE;

  function isVisible(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function hasLayoutBox(el) {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") return false;
    return el.offsetWidth > 0 || el.offsetHeight > 0 || el.getClientRects().length > 0;
  }

  function isLibraryContext() {
    const host = location.hostname.toLowerCase();
    if (host === "medical.uworld.com") return false;
    const url = (location.pathname + " " + location.search + " " + location.hash).toLowerCase();
    return /\/articleslibrary(\/|$|\?)/.test(url);
  }

  function applyFocusStyles() {
    const STYLE_ID = "uwlib-reader-focus";
    if (!isLibraryContext()) {
      const existing = document.getElementById(STYLE_ID);
      if (existing) existing.remove();
      return;
    }
    if (document.getElementById(STYLE_ID)) return;

    const style = document.createElement("style");
    style.id = STYLE_ID;
    // Never force display:none on div.article-gallery — we click UWorld's own native
    // collapse/expand control so no article text is obscured and images stay toggleable.
    style.textContent = `
      html, body {
        overflow-x: hidden !important;
      }
      div.article-content-screen {
        justify-content: center !important;
      }
      div.article-content-screen > div:not(.article-gallery),
      div.article-left-content {
        max-width: 100% !important;
        flex: 1 1 auto !important;
        margin-left: auto !important;
        margin-right: auto !important;
        box-sizing: border-box !important;
      }
      div.article-content-screen img {
        max-width: 100% !important;
        height: auto !important;
      }
      div.article-content-screen table {
        max-width: 100% !important;
        overflow-x: auto !important;
      }

      /* Fit UWorld's Exhibit Display modal & image cleanly inside narrow Anki panes.
         UWorld hardcodes inline width:663px/left:-43.5px/height:window.innerHeight on
         .exhibit and .image-zoom*, which clips images and hides the zoom footer. */
      div.cdk-overlay-pane.exhibits-dialog-container {
        max-width: 96vw !important;
        width: min(94vw, 900px) !important;
        max-height: 92vh !important;
        height: min(88vh, 800px) !important;
      }
      div.cdk-overlay-pane.exhibits-dialog-container mat-dialog-container {
        width: 100% !important;
        height: 100% !important;
        padding: 0 !important;
        overflow: hidden !important;
        display: flex !important;
        flex-direction: column !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits {
        width: 100% !important;
        height: 100% !important;
        max-width: 100% !important;
        max-height: 100% !important;
        display: flex !important;
        flex-direction: column !important;
        overflow: hidden !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits div.exhibits-header {
        flex: 0 0 auto !important;
        width: 100% !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits div.exhibits-body {
        flex: 1 1 auto !important;
        min-height: 0 !important;
        width: 100% !important;
        height: auto !important;
        max-height: 100% !important;
        overflow: hidden !important;
        display: flex !important;
        flex-direction: column !important;
        padding: 0 8px !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits mat-tab-group.exhibit-tabs,
      div.uworld-exhibits div.mat-tab-body-wrapper,
      div.uworld-exhibits mat-tab-body.mat-tab-body-active,
      div.uworld-exhibits div.mat-tab-body-content {
        flex: 1 1 auto !important;
        min-height: 0 !important;
        width: 100% !important;
        height: 100% !important;
        max-height: 100% !important;
        overflow: hidden !important;
        display: flex !important;
        flex-direction: column !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits div.exhibit {
        position: relative !important;
        left: 0 !important;
        top: 0 !important;
        margin: 0 !important;
        width: 100% !important;
        height: 100% !important;
        max-width: 100% !important;
        max-height: 100% !important;
        flex: 1 1 auto !important;
        min-height: 0 !important;
        display: flex !important;
        flex-direction: column !important;
        overflow: hidden !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits div.image-zoom,
      div.uworld-exhibits div.image-zoom-body {
        width: 100% !important;
        height: 100% !important;
        max-width: 100% !important;
        max-height: 100% !important;
        flex: 1 1 auto !important;
        min-height: 0 !important;
        overflow: hidden !important;
        display: flex !important;
        flex-direction: column !important;
        box-sizing: border-box !important;
      }
      div.uworld-exhibits div.image-zoom-body > div {
        flex: 1 1 auto !important;
        min-height: 0 !important;
        width: 100% !important;
        height: 100% !important;
        overflow: hidden !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
      }
      /* Leave inline transform untouched so UWorld's native Zoom In / Out / Reset / pan keep working. */
      div.uworld-exhibits div.pinch-zoom-content {
        width: 100% !important;
        height: 100% !important;
        max-width: 100% !important;
        max-height: 100% !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        transform-origin: center center !important;
      }
      div.uworld-exhibits div.pinch-zoom-content img {
        max-width: 100% !important;
        max-height: 100% !important;
        width: auto !important;
        height: auto !important;
        object-fit: contain !important;
        display: block !important;
        margin: auto !important;
      }
      div.uworld-exhibits div.exhibits-footer {
        flex: 0 0 auto !important;
        width: 100% !important;
        min-height: 40px !important;
        position: relative !important;
        background: #ffffff !important;
        border-top: 1px solid #e5e7eb !important;
        box-sizing: border-box !important;
      }
    `;
    (document.head || document.documentElement).appendChild(style);
  }

  function getGallerySeparator() {
    return document.querySelector(
      'div[automationid="div-articles-articlecontent-article-content-separator"], div.article-content-separator'
    );
  }

  function isGalleryCollapsed() {
    const sep = getGallerySeparator();
    if (sep && sep.classList.contains("right-side-collapsed")) return true;
    const icon = document.querySelector(
      'i[automationid="i-articles-articlecontent-expand-collapse-icon"]'
    );
    if (icon && icon.classList.contains("fa-angle-left")) return true;
    const gallery = document.querySelector("div.article-gallery");
    return !gallery || !hasLayoutBox(gallery);
  }

  function revealGalleryDividerButton() {
    const sep = getGallerySeparator();
    if (!sep) return;
    try {
      const r = sep.getBoundingClientRect();
      const opts = {
        bubbles: true,
        cancelable: true,
        view: window,
        clientX: (r.left + r.right) / 2,
        clientY: Math.min(window.innerHeight - 20, Math.max(120, r.top + 80)),
      };
      sep.dispatchEvent(new PointerEvent("pointerover", opts));
      sep.dispatchEvent(new PointerEvent("pointerenter", { ...opts, bubbles: false }));
      sep.dispatchEvent(new MouseEvent("mouseover", opts));
      sep.dispatchEvent(new MouseEvent("mouseenter", { ...opts, bubbles: false }));
      sep.dispatchEvent(new MouseEvent("mousemove", opts));
    } catch (_e) {}
  }

  function findGalleryToggleButton() {
    const exact = document.querySelector(
      'div[automationid="div-articles-articlecontent-right-side-collapsed"], div.expand-collapse-icon'
    );
    if (exact) return exact;
    const icon = document.querySelector(
      'i[automationid="i-articles-articlecontent-expand-collapse-icon"]'
    );
    return icon || null;
  }

  function findGalleryCollapseButton() {
    if (isGalleryCollapsed()) return null;
    return findGalleryToggleButton();
  }

  function findGalleryExpandButton() {
    if (!isGalleryCollapsed()) return null;
    return findGalleryToggleButton();
  }

  function isOuterSidebarOpen() {
    // Check Angular Material drawer class first (most reliable).
    const drawer = document.querySelector("mat-sidenav.mat-drawer-opened, mat-drawer.mat-drawer-opened, .mat-sidenav.mat-drawer-opened");
    if (drawer && isVisible(drawer) && drawer.getBoundingClientRect().width > 120) return true;
    // Fallback: visible wide nav-row link on the left edge.
    const navLinks = Array.from(document.querySelectorAll("mat-list-item.nav-row a, mat-list-item a"));
    const known = new Set([
      "dashboard",
      "study planner",
      "medical library",
      "qbank",
      "flashcards",
      "my notebook",
      "reset options",
    ]);
    for (const a of navLinks) {
      if (!hasLayoutBox(a)) continue;
      const txt = (a.textContent || "").replace(/\s+/g, " ").trim().toLowerCase();
      if (!known.has(txt)) continue;
      const r = a.getBoundingClientRect();
      if (r.width > 60 && r.left < 200) return true;
    }
    return false;
  }

  function isLeftNavigatorOpen() {
    const list = document.querySelector("div.articles-list");
    if (list && hasLayoutBox(list) && list.getBoundingClientRect().width > 80) return true;
    const leftSide = document.querySelector("div.left-side");
    if (leftSide && hasLayoutBox(leftSide) && leftSide.getBoundingClientRect().width > 80) return true;
    // Only trust toggle button x-position when the outer drawer isn't pushing it right.
    if (!isOuterSidebarOpen()) {
      const btn = findLeftNavToggleButton();
      if (btn && btn.getBoundingClientRect().left > 90) return true;
    }
    return false;
  }

  function findOuterToggleButton() {
    const selectors = [
      'a.toggle-btn[aria-label="Toggle navigation menu"]',
      'a.toggle-btn',
      '[aria-label="Toggle navigation menu"]',
    ];
    for (const sel of selectors) {
      const btn = document.querySelector(sel);
      if (btn && hasLayoutBox(btn)) return btn;
    }
    return null;
  }

  function findLeftNavToggleButton() {
    const selectors = [
      'button[automationid="btn-articles-articlessearch-menu"]',
      'button.articles-library-left-nav-toggle',
      '[automationid="btn-articles-articlessearch-menu"]',
      '.articles-library-left-nav-toggle',
    ];
    for (const sel of selectors) {
      const btn = document.querySelector(sel);
      if (btn && hasLayoutBox(btn)) return btn;
    }
    return null;
  }

  function isLibraryReady() {
    if (!isLibraryContext()) return false;
    if (document.readyState !== "complete") return false;

    // Wait while any Angular / UWorld loading spinner or progress bar is visible.
    const loaders = document.querySelectorAll(
      'mat-spinner, mat-progress-spinner, mat-progress-bar, .spinner, .loading-spinner, .loading-overlay, [role="progressbar"]'
    );
    for (const loader of loaders) {
      if (isVisible(loader)) return false;
    }

    // Do NOT require article-left-content text or wide screen width — when all 3 sidebars
    // are open on cold start inside a narrow Anki pane, UWorld squeezes the article to 0px,
    // and the landing/search view may have no article body yet. Closing the sidebars first
    // is what makes the content readable!
    const hasSearch = Boolean(findSearchInput());
    const hasLeftToggle = Boolean(findLeftNavToggleButton());
    const hasScreen = Boolean(document.querySelector("div.article-content-screen"));
    return hasSearch || hasLeftToggle || hasScreen;
  }

  function triggerClick(el) {
    if (!el) return false;
    try {
      el.click();
      return true;
    } catch (_e) {
      return false;
    }
  }

  function centerMainContent() {
    if (!isLibraryContext()) return false;
    try {
      window.scrollTo({ left: 0, top: window.scrollY });
    } catch (_e) {}
    const screen = document.querySelector("div.article-content-screen");
    if (screen && isVisible(screen)) {
      let node = screen;
      while (node && node !== document.body) {
        if (node.scrollLeft) node.scrollLeft = 0;
        node = node.parentElement;
      }
      return true;
    }
    return false;
  }

  function isGalleryOpen() {
    const gallery = document.querySelector("div.article-gallery");
    return Boolean(gallery && hasLayoutBox(gallery));
  }

  function clickGalleryToggle(wantCollapse, onDone) {
    const findBtn = wantCollapse ? findGalleryCollapseButton : findGalleryExpandButton;
    revealGalleryDividerButton();
    const btn = findBtn();
    if (btn && triggerClick(btn)) {
      if (onDone) setTimeout(() => onDone(isGalleryOpen()), 350);
      return true;
    }
    // Retry once slightly after hover so Angular has a frame to render the border handle.
    setTimeout(() => {
      if (wantCollapse !== isGalleryOpen()) {
        if (onDone) onDone(isGalleryOpen());
        return;
      }
      const retryBtn = findBtn();
      if (retryBtn && triggerClick(retryBtn) && onDone) {
        onDone(!wantCollapse);
      }
    }, 180);
    return false;
  }

  function runSequentialAutoCollapse() {
    clearTimeout(STATE.seqTimer);
    STATE.seqTimer = null;
    if (!AUTO_ENABLED || !isLibraryContext()) return;
    if (!isLibraryReady()) {
      if (STATE.seqRetries < 8) {
        STATE.seqRetries += 1;
        STATE.seqTimer = setTimeout(runSequentialAutoCollapse, 400);
      }
      return;
    }
    STATE.seqRetries = 0;

    const now = Date.now();
    if (now < STATE.busyUntil) {
      STATE.seqTimer = setTimeout(runSequentialAutoCollapse, STATE.busyUntil - now + 40);
      return;
    }

    // Collapse outer drawer FIRST so the inner navigator's coordinates aren't shifted by the outer drawer.
    // Only latch each flag once its control exists in the DOM (or the drawer is confirmed closed) so
    // cold-start Angular lazy rendering doesn't skip a sidebar that mounts a moment later.
    if (!STATE.outerAttempted) {
      if (isOuterSidebarOpen()) {
        const outerBtn = findOuterToggleButton();
        if (outerBtn && triggerClick(outerBtn)) {
          STATE.lastClosed.outer = true;
          STATE.outerAttempted = true;
          STATE.busyUntil = Date.now() + 550;
          STATE.seqTimer = setTimeout(runSequentialAutoCollapse, 600);
          return;
        }
      } else if (findOuterToggleButton() || findLeftNavToggleButton()) {
        STATE.outerAttempted = true;
      }
    }

    if (!STATE.innerAttempted) {
      if (isLeftNavigatorOpen()) {
        const leftBtn = findLeftNavToggleButton();
        if (leftBtn && triggerClick(leftBtn)) {
          STATE.lastClosed.inner = true;
          STATE.innerAttempted = true;
          STATE.busyUntil = Date.now() + 550;
          STATE.seqTimer = setTimeout(runSequentialAutoCollapse, 600);
          return;
        }
      } else if (findLeftNavToggleButton()) {
        STATE.innerAttempted = true;
      }
    }

    applyFocusStyles();

    if (!STATE.galleryAttempted && AUTO_HIDE_FIGURES) {
      if (isGalleryOpen()) {
        STATE.lastClosed.gallery = true;
        STATE.galleryAttempted = true;
        clickGalleryToggle(true, () => {
          centerMainContent();
        });
        STATE.busyUntil = Date.now() + 550;
        return;
      } else if (document.querySelector("div.article-content-screen") && findGalleryToggleButton()) {
        STATE.galleryAttempted = true;
      }
    }

    centerMainContent();
  }

  function collapseOnce(force, toggleGalleryIfClosed) {
    if (!force && !AUTO_ENABLED) return { left: false, inner: false, right: false, skipped: true };
    if (!force && !isLibraryReady()) return { left: false, inner: false, right: false, skipped: true };

    if (!force) {
      runSequentialAutoCollapse();
      return { left: false, inner: false, right: false, skipped: false, scheduled: true };
    }

    const outerOpenBefore = isOuterSidebarOpen();
    const innerOpenBefore = isLeftNavigatorOpen();
    const rightOpenBefore = isGalleryOpen();
    const outerBtn = findOuterToggleButton();
    const leftBtn = findLeftNavToggleButton();
    if (outerOpenBefore || innerOpenBefore || rightOpenBefore) {
      STATE.lastClosed = { outer: outerOpenBefore, inner: innerOpenBefore, gallery: rightOpenBefore };
    }

    let closedOuter = false;
    let closedInner = false;
    let closedRight = false;

    // Close outer drawer FIRST so inner navigator checks aren't offset by the outer drawer width.
    clearTimers();
    if (outerOpenBefore && outerBtn) {
      STATE.outerAttempted = true;
      closedOuter = triggerClick(outerBtn);
    }
    if (innerOpenBefore && leftBtn) {
      STATE.innerAttempted = true;
      closedInner = true;
      const clickInner = () => {
        if (isLeftNavigatorOpen()) {
          const freshLeft = findLeftNavToggleButton();
          if (freshLeft) triggerClick(freshLeft);
        }
      };
      if (closedOuter) setTimeout(clickInner, 500);
      else clickInner();
    }

    applyFocusStyles();
    let galleryBtnFound = Boolean(findGalleryCollapseButton());
    if (rightOpenBefore) {
      STATE.galleryAttempted = true;
      const delayGallery = (closedOuter ? 500 : 0) + (closedInner ? 500 : 0);
      if (delayGallery > 0) {
        closedRight = true;
        setTimeout(() => {
          if (isGalleryOpen()) clickGalleryToggle(true, () => centerMainContent());
        }, delayGallery);
      } else {
        closedRight = clickGalleryToggle(true, () => centerMainContent());
      }
      galleryBtnFound = galleryBtnFound || closedRight;
    } else if (toggleGalleryIfClosed && !outerOpenBefore && !innerOpenBefore) {
      STATE.galleryAttempted = true;
      clickGalleryToggle(false, () => centerMainContent());
    }

    const centered = centerMainContent();
    return {
      left: closedOuter,
      inner: closedInner,
      right: closedRight,
      leftOpenBefore: outerOpenBefore,
      innerOpenBefore,
      rightOpenBefore,
      outerBtnFound: Boolean(outerBtn),
      leftBtnFound: Boolean(leftBtn),
      galleryBtnFound,
      galleryHidden: !rightOpenBefore || closedRight,
      centered,
      skipped: false,
    };
  }

  function findSearchInput() {
    const exact = document.querySelector(
      'input[automationid="txt-articles-articlessearch-search-text"], input.search-input[placeholder*="Search Medical Library" i]'
    );
    if (exact && isVisible(exact) && !exact.disabled) return exact;
    const fallback = document.querySelector('input[placeholder*="Search" i], input[type="search"]');
    return fallback && isVisible(fallback) && !fallback.disabled ? fallback : null;
  }

  function setNativeInputValue(input, value) {
    try {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
      if (setter) setter.call(input, value);
      else input.value = value;
    } catch (_e) {
      input.value = value;
    }
    input.dispatchEvent(new Event("input", { bubbles: true, cancelable: true }));
    input.dispatchEvent(new Event("change", { bubbles: true, cancelable: true }));
  }

  function runSearch(term) {
    const query = String(term || "").trim();
    if (!query) return { ok: false, reason: "empty" };
    const input = findSearchInput();
    if (!input) return { ok: false, reason: "no_search_input" };

    input.focus();
    setNativeInputValue(input, query);
    setTimeout(() => {
      input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      input.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
      setTimeout(() => {
        applyFocusStyles();
        centerMainContent();
      }, 450);
    }, 80);
    return { ok: true, found: true };
  }

  function clearTimers() {
    if (STATE.watchTimer) {
      clearInterval(STATE.watchTimer);
      STATE.watchTimer = null;
    }
    if (STATE.seqTimer) {
      clearTimeout(STATE.seqTimer);
      STATE.seqTimer = null;
    }
  }

  function startReadyWatcher() {
    if (!AUTO_ENABLED || !isLibraryContext()) return;
    if (STATE.outerAttempted && STATE.innerAttempted && (!AUTO_HIDE_FIGURES || STATE.galleryAttempted)) {
      return;
    }
    if (STATE.watchTimer) return;

    // Never start touching sidebars until the browser finishes the initial document load.
    if (document.readyState !== "complete") {
      if (!STATE.waitingForLoad) {
        STATE.waitingForLoad = true;
        window.addEventListener(
          "load",
          () => {
            STATE.waitingForLoad = false;
            setTimeout(startReadyWatcher, 300);
          },
          { once: true }
        );
      }
      return;
    }

    STATE.readyChecks = 0;
    STATE.watchStart = Date.now();
    STATE.watchTimer = setInterval(() => {
      if (!isLibraryContext()) {
        clearTimers();
        return;
      }
      // Stop polling after 30s if the page never settles into a Medical Library layout
      // (cold-start login -> Subscriptions -> QBank -> Library can take >15s).
      if (Date.now() - STATE.watchStart > 30000) {
        clearTimers();
        return;
      }
      if (isLibraryReady()) {
        STATE.readyChecks += 1;
        // Require 2 consecutive quiet checks (~700ms total) so Angular finishes rendering & resizing.
        if (STATE.readyChecks >= 2) {
          clearInterval(STATE.watchTimer);
          STATE.watchTimer = null;
          runSequentialAutoCollapse();
        }
      } else {
        STATE.readyChecks = 0;
      }
    }, 350);
  }

  function scheduleForRoute() {
    const routeKey = location.pathname + location.search + location.hash;
    if (routeKey === STATE.lastRoute) return;
    STATE.lastRoute = routeKey;

    const inLibrary = isLibraryContext();
    const enteredLibrary = inLibrary && !STATE.wasInLibrary;
    STATE.wasInLibrary = inLibrary;

    if (!inLibrary) {
      clearTimers();
      STATE.outerAttempted = false;
      STATE.innerAttempted = false;
      STATE.galleryAttempted = false;
      return;
    }

    // Apply Exhibit Display & reader layout CSS immediately on entering Medical Library
    // so figures opened right away fit cleanly inside the pane without clipping.
    applyFocusStyles();

    // Reset one-shot flags only when newly entering Medical Library from another UWorld section.
    // Switching between articles inside the library won't re-toggle sidebars you intentionally opened.
    if (enteredLibrary) {
      clearTimers();
      STATE.outerAttempted = false;
      STATE.innerAttempted = false;
      STATE.galleryAttempted = false;
      STATE.seqRetries = 0;
      STATE.busyUntil = 0;
      STATE.lastClosed = {};
      startReadyWatcher();
    }
  }

  function reopenSidebars() {
    clearTimers();
    const last = STATE.lastClosed;
    STATE.lastClosed = {};
    const leftBtn = findLeftNavToggleButton();
    const outerBtn = findOuterToggleButton();
    const nothingSaved = !last.outer && !last.inner && !last.gallery;
    const wantInner = Boolean(leftBtn && (last.inner || nothingSaved));
    const wantOuter = Boolean(outerBtn && (last.outer || (nothingSaved && !leftBtn)));
    const wantGallery = Boolean(last.gallery && findGalleryToggleButton());
    // Don't let auto-collapse close what was just asked for.
    STATE.outerAttempted = true;
    STATE.innerAttempted = true;
    if (wantGallery) STATE.galleryAttempted = true;

    // Inner menu first: the outer drawer shifts the positions used to tell whether it's open.
    if (wantInner) triggerClick(leftBtn);
    if (wantOuter) {
      setTimeout(() => {
        if (!isOuterSidebarOpen()) triggerClick(findOuterToggleButton());
      }, wantInner ? 500 : 0);
    }
    if (wantGallery) clickGalleryToggle(false);
    return { opened: wantInner || wantOuter || wantGallery, galleryShown: wantGallery };
  }

  // One button: close every open sidebar, or reopen the ones that were closed last.
  window.__uwlibToggleSidebars = function() {
    if (!isLibraryContext()) return { skipped: true };
    if (isOuterSidebarOpen() || isLeftNavigatorOpen() || isGalleryOpen()) {
      return collapseOnce(true, false);
    }
    return reopenSidebars();
  };

  window.__uwlibCollapseSidebars = function(force, toggleGalleryIfClosed) {
    if (force) {
      STATE.outerAttempted = false;
      STATE.innerAttempted = false;
      STATE.galleryAttempted = false;
      STATE.busyUntil = 0;
      const allowToggleOpen =
        typeof toggleGalleryIfClosed === "boolean" ? toggleGalleryIfClosed : true;
      return collapseOnce(true, allowToggleOpen);
    }
    startReadyWatcher();
    return { skipped: !isLibraryReady(), scheduled: true };
  };

  window.__uwlibCloseSidebarsOnly = function() {
    return window.__uwlibCollapseSidebars(true, false);
  };

  window.__uwlibToggleFigures = function(showExplicit) {
    const isCurrentlyOpen = isGalleryOpen();
    const wantShow = typeof showExplicit === "boolean" ? showExplicit : !isCurrentlyOpen;
    STATE.galleryAttempted = true;

    if (wantShow && !isCurrentlyOpen) {
      const clicked = clickGalleryToggle(false);
      return { galleryHidden: false, clicked };
    }
    if (!wantShow && isCurrentlyOpen) {
      const clicked = clickGalleryToggle(true);
      return { galleryHidden: true, clicked };
    }
    return { galleryHidden: !isCurrentlyOpen, clicked: false };
  };

  window.__uwlibSearchLibrary = function(term) {
    return runSearch(term);
  };

  STATE.userSearches = Array.isArray(STATE.userSearches) ? STATE.userSearches : [];
  window.__uwlibDrainUserSearches = function() {
    const out = STATE.userSearches.slice();
    STATE.userSearches.length = 0;
    return out;
  };

  if (!STATE.hooked) {
    STATE.hooked = true;
    const origPush = history.pushState;
    const origReplace = history.replaceState;
    history.pushState = function() {
      const res = origPush.apply(this, arguments);
      setTimeout(scheduleForRoute, 60);
      return res;
    };
    history.replaceState = function() {
      const res = origReplace.apply(this, arguments);
      setTimeout(scheduleForRoute, 60);
      return res;
    };
    window.addEventListener("popstate", () => setTimeout(scheduleForRoute, 60));
    window.addEventListener("hashchange", () => setTimeout(scheduleForRoute, 60));

    // Record real user-typed searches in Medical Library so Back/Forward can revisit them.
    document.addEventListener("keydown", (ev) => {
      if (!ev.isTrusted || ev.key !== "Enter" || !isLibraryContext()) return;
      const target = ev.target;
      if (!target || target.nodeType !== 1 || target.tagName !== "INPUT") return;
      const autoId = target.getAttribute("automationid") || "";
      const placeholder = (target.getAttribute("placeholder") || "").toLowerCase();
      if (autoId !== "txt-articles-articlessearch-search-text" && !placeholder.includes("search medical library")) {
        return;
      }
      const term = String(target.value || "").replace(/\s+/g, " ").trim();
      if (term.length < 2 || term.length > 100) return;
      const prev = STATE.userSearches[STATE.userSearches.length - 1];
      if (!prev || prev.toLowerCase() !== term.toLowerCase()) {
        STATE.userSearches.push(term);
        if (STATE.userSearches.length > 30) STATE.userSearches.shift();
      }
    }, true);

    // Automatically expand FIGURES / TABLES via UWorld's native button when clicking an inline figure/table link!
    document.addEventListener("click", (ev) => {
      if (!isLibraryContext()) return;
      const target = ev.target && ev.target.closest ? ev.target.closest("a, button, span, [role='button']") : null;
      if (!target) return;
      const txt = (target.textContent || "").trim().toLowerCase();
      if (/^(figure|fig\.?|table)\s*\d+/.test(txt)) {
        applyFocusStyles();
        if (!isGalleryOpen()) {
          STATE.galleryAttempted = true;
          clickGalleryToggle(false);
        }
      }
    }, true);
  }

  scheduleForRoute();
})();
"""
    )
