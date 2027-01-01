![UHub — Study Hub for UWorld (Unofficial)](docs/screenshots/header_banner.png)

# UHub — Study Hub for UWorld (Unofficial) — Public Edition

[![UHub Beginner Tutorial](docs/media/video_thumbnail.png)](https://black8sheep.github.io/study-hub-for-uworld/)

New to Anki? See the [beginner tutorial](https://black8sheep.github.io/study-hub-for-uworld/) or [written steps](TUTORIAL.md).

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
  - One compact top bar: Back (`‹`), Forward (`›`), Reload (`↻`), the current card's QIDs (click to copy), `50% | 65% | Full`, **side menus** (closes UWorld's open sidebars, or reopens the ones closed last), **`▾`**, **`⋯`** and Hide (`×`).
  - **`▾`** opens a tools row with search, Create Test, Find Cards, Figures, saved pages and zoom. **`⋯`** lists every tool, plus UWorld Home, side menus, Open in Default Browser and Settings.
- **Reading & Layout Comfort (No UWorld Images Saved)**
  - Auto-opens Medical Library after sign-in and collapses left/right side menus **only after UWorld finishes loading** (zero flickering).
  - Fits UWorld's **Exhibit Display** modal cleanly inside narrow Anki panes using CSS (`object-fit: contain`) so diagrams remain readable while preserving UWorld's native zoom/pan controls.
- **Built-in Find Cards from UWorld**
  - Detects the active `Question Id` inside the test player so **`Find Cards #15864`** opens matching AnKing/Anki cards in Anki's Card Browser in one click.
  - Use **`▾`** to look up all visited questions from the block or open the manual QID search dialog.
- **Ask Gemini: AI Chat Beside Your Cards (Optional)**
  - Highlight text on a card or in UWorld, right-click → **Ask Gemini**, edit your question and send it. Answers stream in as they're written, and you can ask follow-ups.
  - Switch with the **`UHub | Gemini`** tabs, or press `Ctrl+Shift+G`. Layouts that show both side by side have an **`AI`** button in UHub's top bar instead.
  - One compact header: pick the **Gemini model**, start a **New Chat**, resize with `50% | 65% | Full`, or choose from five positions in **Layout ▾**. **`⋯`** has the AI settings and anything that doesn't fit in a narrow pane.
  - Press **+ Card** to include the card you're on: only the question before you flip it, or the question and answer after. **Images** stays off until you check it, and applies to that one question.
  - Moving to a different card starts a new chat. Flipping the card keeps it.
  - **+ Lecture Note** condenses the chat into one short sentence, with no bullets, and adds it to the card's **Lecture Notes** field. Anki's Undo removes it. The button needs a note type with that field, such as AnKing.
  - If a model is slow or overloaded, another Gemini model answers instead, and the chat says so.
  - Uses **your own Gemini API key** ([get one from Google](https://aistudio.google.com/apikey)), stored in your OS keychain. Nothing is sent to Google until you press **Ask** or **+ Lecture Note**. AI answers can be wrong, so check anything important.
- **Comfortable to Read**
  - Follows Anki's light or dark theme, and has a text size setting (80–150%) for UHub's bars and the chat pane in **Settings → General**.
  - Settings opens as part of Anki's window, for smoother use in macOS fullscreen.
- **Card → UWorld Workflow**
  - Highlight any term (2–80 chars) on a flashcard to search UWorld's live Medical Library search bar.
  - Track missed session QIDs separately for **Step 1**, **Step 2 CK**, and **Step 3**, then customize **Tutor / Regular**, **Timed / Untimed**, **Step 2 Review / Shelf Review**, block cap (`1–40`), and QIDs in the **Create Custom UWorld Test** dialog (auto-skips inactive/already-used QIDs).
  - Convert finished UWorld blocks into a **Filtered Deck** or schedule matching AnKing cards **due today (or any day offset)** with automatic unsuspending — right inside UHub (`Find Cards ▾ → Convert Set to Study Deck…`) or from Chrome via **UHub Bridge**.
  - Optional encrypted login autofill via your OS keychain (**macOS Keychain** / Linux Secret Service / `keyring`) — passwords are never stored in `config.json`.

## Three Free Ways to Convert Finished Blocks → Anki Decks

1. **Inside UHub (no extension needed):** Open any finished UWorld **Test Results** page inside UHub and click **Find Cards ▾ → Convert Set to Study Deck…** (auto-detects all QIDs and separates **All** vs **Incorrect**).
2. **From any browser (Chrome / Safari / Arc / Firefox — no extension needed):** On UWorld's **Test Results** page, click **Question List**, copy the comma-separated QIDs, and open **Anki → `Tools → UHub → Convert UWorld Set to Deck…`** (auto-reads your clipboard).
3. **1-click Chrome extension (`UHub Bridge` — free, no Chrome Web Store needed):** Follow the **[30-second Chrome setup guide →](CHROME_EXTENSION.md)** *(uses `study_hub_chrome_extension.zip` from [GitHub Releases](https://github.com/black8sheep/study-hub-for-uworld/releases/latest)).*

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
- `Ctrl+Shift+G` — Show / hide the AI chat pane

On a Mac, use `Cmd` for `Ctrl` and `Option` for `Alt`.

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
