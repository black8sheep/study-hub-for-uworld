# UHub — Study Hub for UWorld (Unofficial) — Configuration

> Independent, unofficial community add-on. Not affiliated with, endorsed by, or sponsored by UWorld or Ankitects Pty Ltd. Does not include, copy, scrape, or save copyrighted UWorld images or content.

- **uworld_home_url**: Start URL opened inside the embedded UWorld window (`⌂` Home button).
- **uworld_medical_library_url**: Automatically learned whenever you open the real Medical Library inside `apps.uworld.com/.../articleslibrary/...` (used once you're signed in inside `apps.uworld.com` so UWorld's session token is already initialized). Leave blank to let the add-on learn it automatically.
- **study_exam**: The USMLE exam you are currently studying for (`"step1"`, `"step2"`, `"step3"`). Leave blank to be prompted once on first open.
- **uworld_library_url_template**: Optional custom search URL template (`{query}` is URL-encoded). Leave blank by default — searching or looking up a card term copies it to your clipboard so you can paste it into UWorld's in-app search without leaving your session.
- **default_layout**: Initial layout when opening UWorld: `"docked"` (built into the same Anki window, recommended) or `"floating"` (separate pop-out window).
- **dock_width_ratio**: Fraction of Anki's window width given to the docked UWorld pane (e.g., `0.55` = 55% UWorld / 45% flashcards).
- **browser_zoom**: Default zoom factor for the embedded UWorld browser (e.g., `0.75` = 75%).
- **use_compatible_user_agent**: Send a standard desktop Chrome User-Agent string instead of QtWebEngine's default string to avoid "browser not supported" warnings.
- **custom_user_agent**: Optional custom User-Agent override (leave blank to auto-match your OS).
- **auto_collapse_uworld_sidebars**: Automatically click UWorld's own close/collapse buttons for the Medical Library navigation sidebars when opening a library article.
- **auto_hide_figures_panel**: Auto-collapse the right `FIGURES / TABLES` panel for extra reading width (toggle anytime with the **`Figures`** button, and automatically expands when clicking an inline figure/table link).
- **auto_search_on_highlight**: Automatically type and search highlighted text from an Anki card (2–80 characters) directly inside UWorld's in-app search box and center the results.
- **auto_open_library_after_login**: Automatically open your saved Medical Library bookmark (or click UWorld's **Medical Library** launch button) once after signing in.
- **auto_fill_login**: Automatically fill your saved UWorld username and password from your OS encrypted keychain (**macOS Keychain** / Linux Secret Service / `keyring`) whenever the UWorld login page appears over HTTPS. Passwords are never saved in `config.json`.
- **create_test_mode**: Default test mode when creating a block from missed cards: `"tutor"`, `"regular"`, or `"keep"` (leave UWorld's current selection).
- **create_test_timing**: Default timing mode: `"untimed"`, `"timed"`, or `"keep"`.
- **create_test_max_qids**: Maximum questions per block (`1–40`, default `40`).
- **auto_click_generate_test**: Automatically click **Generate Test** after filling QIDs (uncheck to pause and review first).
- **unassigned_qid_step**: Optional bucket (`""`, `"step1"`, `"step2"`, `"step3"`) for generic `#UWorld::[QID]` tags that don't specify a Step number.
- **create_test_urls**: Per-exam pinned URLs (`step1`, `step2`, `step3`) pointing directly to each QBank's **Create Test** page so `Create Test ▾` jumps straight there without hunting through menus.
- **bookmarks**: Quick-access chip buttons shown above the embedded browser (`label` + `url`).
- **show_qid_badges**: Parse AnKing-style `#UWorld::*::[QID]` tags on the current card and show them in a compact strip at the top with a Copy button.
- **shortcut_toggle_sidebar**: Keyboard shortcut to show/hide the UWorld window.
- **shortcut_lookup_selection**: Keyboard shortcut to copy selected card text and jump to the UWorld window.
