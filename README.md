![UHub — Study Hub for UWorld (Unofficial)](docs/screenshots/header_banner.png)

# UHub — Study Hub for UWorld (Unofficial) — Public Edition

> **Disclaimer:** This is an independent, unofficial community add-on for Anki. It is **not affiliated with, endorsed by, or sponsored by UWorld or Ankitects Pty Ltd**. You must hold your own active, paid UWorld subscription to sign in. This add-on **does not include, redistribute, copy, screenshot, or save copyrighted UWorld images or content**.

## Preview & Quick Guide

### Step 1 — Open UHub from Anki
![Step 1: Open UHub from Anki](docs/screenshots/screenshot_1_overview.png)

### Step 2 — Study Side-by-Side (or Full Screen)
![Step 2: Study Side-by-Side](docs/screenshots/screenshot_2_docked.png)

### Step 3 — Customize Settings & Saved Login
![Step 3: Customize Settings](docs/screenshots/screenshot_3_settings.png)

### Step 4 — Create Custom UWorld Exams from Incorrects
![Step 4: Create Custom UWorld Exams from Incorrects](docs/screenshots/screenshot_4_create_test.png)

### Step 5 — Convert Finished Blocks into Anki Decks (In-App + Chrome)
![Step 5: Convert Finished Blocks into Anki Decks](docs/screenshots/screenshot_5_convert_set.png)

## Features

- **Single-Window Docked Study Pane (`50% | 65% | Full`)**
  - Docks cleanly inside Anki's main window with persistent login storage (`user_files/browser_profile`).
  - Switch to **`Full`** after finishing flashcards for distraction-free QBank blocks (automatically switches zoom to **`100%`**, and restores your docked zoom when you exit).
  - Compact toolbar: Back (`‹`), Forward (`›`), Reload (`↻`), Home (`⌂`), URL/search bar, `50% | 65% | Full`, Zoom (`−` `75%` `+`), **`⋯`** utility menu (`Close Left & Right Side Menus`, `Pin Medical Library`, `Open in Default Browser`, `Settings & Saved Login…`), and Hide (`×`).
- **Reading & Layout Comfort (No Content Copying/Saving)**
  - Auto-opens Medical Library after sign-in and collapses left/right side menus **only after UWorld finishes loading** (zero flickering).
  - Fits UWorld's **Exhibit Display** modal cleanly inside narrow Anki panes using CSS (`object-fit: contain`) so diagrams remain readable while preserving UWorld's native zoom/pan controls.
- **Built-in Find Cards from UWorld**
  - Detects the active `Question Id` inside the test player so **`Find Cards #15864`** opens matching AnKing/Anki cards in Anki's Card Browser in one click.
  - Use **`▾`** to look up all visited questions from the block or open the manual QID search dialog.
- **Card → UWorld Workflow**
  - Highlight any term (2–80 chars) on a flashcard to search UWorld's live Medical Library search bar.
  - Track missed session QIDs separately for **Step 1**, **Step 2 CK**, and **Step 3**, then customize **Tutor / Regular**, **Timed / Untimed**, **Step 2 Review / Shelf Review**, block cap (`1–40`), and QIDs in the **Create Custom UWorld Test** dialog (auto-skips inactive/already-used QIDs).
  - Convert finished UWorld blocks into a **Filtered Deck** or schedule matching AnKing cards **due today (or any day offset)** with automatic unsuspending — right inside UHub (`Find Cards ▾ → Convert Set to Study Deck…`) or from Chrome via **UHub Bridge**.
  - Optional encrypted login autofill via your OS keychain (**macOS Keychain** / Linux Secret Service / `keyring`) — passwords are never stored in `config.json`.

## Three Free Ways to Convert Finished Blocks → Anki Decks

1. **Inside UHub (no extension needed):** Open any finished UWorld **Test Results** page inside UHub and click **Find Cards ▾ → Convert Set to Study Deck…** (auto-detects all QIDs and separates **All** vs **Incorrect**).
2. **From any browser (Chrome / Safari / Arc / Firefox — no extension needed):** On UWorld's **Test Results** page, click **Question List**, copy the comma-separated QIDs, and open **Anki → `Tools → UHub → Convert UWorld Set to Deck…`** (auto-reads your clipboard).
3. **1-click Chrome extension (`UHub Bridge` — free, no Chrome Web Store needed):**
   ![Install UHub Bridge in Chrome](docs/screenshots/screenshot_6_chrome_install.png)
   1. Download and unzip `study_hub_chrome_extension.zip` from [GitHub Releases](https://github.com/black8sheep/study-hub-for-uworld/releases/latest) (or use the `chrome_extension/` folder in this repo).
   2. Open `chrome://extensions`, toggle **Developer mode**, click **Load unpacked**, and pick the unzipped folder.
   3. With Anki open, open a finished UWorld **Test Results** page (or active test tab) in Chrome, click **UHub Bridge**, choose **All** or **Incorrect**, and click **Send to Anki**.

*(Reads only numeric Question IDs, optional correct/incorrect boolean, and test ID/name — connects strictly over local `127.0.0.1`.)*

## Install in Anki

1. Download or build `dist/study_hub_uworld_public.ankiaddon`:
   ```bash
   python3 scripts/package_addon.py
   ```
2. Open **Anki → Tools → Add-ons → Install from file…**
3. Select `dist/study_hub_uworld_public.ankiaddon` and restart Anki.

## Keyboard Shortcuts

- `Ctrl+Shift+U` — Show / hide the UHub pane
- `Ctrl+Alt+U` — Search selected card text

## Running Unit Tests

```bash
python3 -m unittest discover -s tests -t . -v
```

## Free Study Games by black8sheep

- [Black Sheep](https://sleepblacksheep.org/?utm_source=github&utm_medium=readme&utm_campaign=study_hub) — Daily psychiatry & neurology trivia
- [Constellation](https://medconstellation.org/?utm_source=github&utm_medium=readme&utm_campaign=study_hub) — Daily medical syndrome trivia
- [Gram Slam](https://gramslam.org/?utm_source=github&utm_medium=readme&utm_campaign=study_hub) — First-person antibiotic matching game

## Support

If this add-on helps your studying, feel free to support development on [Buy Me a Coffee](https://buymeacoffee.com/sleepblacksheep).

## Terms, Privacy & License

- Provided **"as is"** with no warranty — see [TERMS.md](TERMS.md) for the short Terms of Use & Privacy Notice.
- Licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0-or-later)** — see [LICENSE](LICENSE).
