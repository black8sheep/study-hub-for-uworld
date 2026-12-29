# UHub Bridge — Optional Chrome Extension Setup

Use this **free** companion extension if you finish UWorld blocks in regular Google Chrome instead of inside Anki. *(No Chrome Web Store needed — takes ~30 seconds.)*

> ### **[⬇ Download `study_hub_chrome_extension.zip` (Latest)](https://github.com/black8sheep/study-hub-for-uworld/releases/latest/download/study_hub_chrome_extension.zip)**
> *Or browse all files on [GitHub Releases →](https://github.com/black8sheep/study-hub-for-uworld/releases/latest)*

---

## Step 1: Download & Unzip

1. Click **[`study_hub_chrome_extension.zip`](https://github.com/black8sheep/study-hub-for-uworld/releases/latest/download/study_hub_chrome_extension.zip)** above (or find it under **Assets** on GitHub Releases).
2. Unzip it somewhere permanent (**don't delete the folder afterward** — Chrome loads it from there):
   - **macOS:** Double-click the `.zip` file.
   - **Windows:** Right-click → **Extract All…**

![Download study_hub_chrome_extension.zip from GitHub Releases](docs/screenshots/chrome/step1_download_zip.png)

---

## Step 2: Open `chrome://extensions` & Enable Developer Mode

1. Paste **`chrome://extensions`** into Chrome's address bar and press **Enter**.
2. Toggle **Developer mode** **ON** (top-right corner).
3. Click **Load unpacked** (top-left).

![Open chrome://extensions, enable Developer mode, and click Load unpacked](docs/screenshots/chrome/step2_chrome_extensions.png)

---

## Step 3: Pick the Folder & Pin `UHub Bridge`

4. Select the **unzipped folder** containing `manifest.json` (not an individual file) and click **Select**.
5. Click the puzzle icon 🧩 in Chrome's toolbar and **pin `UHub Bridge`** so it stays one click away.

![Select the unzipped extension folder and pin UHub Bridge](docs/screenshots/chrome/step3_select_folder_and_pin.png)

---

## Step 4: Send a Finished UWorld Block to Anki

1. Keep **Anki** open with **UHub** installed (`1774917853`).
2. In Chrome, open any finished UWorld **Test Results** tab and click the pinned **UHub Bridge** icon.
3. Wait for **`● Connected to Anki`**, pick **All** or **Incorrect**, and click **Send to Anki**.

![Use the UHub Bridge popup to send a finished UWorld block to Anki](docs/screenshots/chrome/step4_send_to_anki.png)

> **Don't want to install the extension?** On any browser (Chrome, Safari, Arc, Firefox), click **Question List** on UWorld's Test Results page, copy the QIDs, and open **Anki → `Tools → UHub → Convert UWorld Set to Deck…`**.

---

## Troubleshooting

- **"Open Anki to connect":** Keep Anki open and confirm **Enable local Chrome Extension bridge** is checked under **Anki → `Tools → UHub → Settings…` → `Decks`**.
- **No QIDs detected:** Open the **Test Results** tab (not **Test Analysis**) with `Show:` set to **All**, or click **`↻`** in the popup to re-scan.
- **Port conflict / pairing token:** Adjust the local port (default `47683`) or set an optional token in **UHub Settings → `Decks`** and under **Connection Settings** in the Chrome popup.
- **Updating later:** Download the newest `.zip`, replace the folder's files, and click **`↻`** on **UHub Bridge** in `chrome://extensions`.

## Privacy & Security

- Connects strictly to **`127.0.0.1`** (your own computer — never exposed to the network).
- Reads **only numeric Question IDs**, optional **correct/incorrect** status, and optional test ID/name.
- Never reads, copies, or stores UWorld question stems, answer choices, explanations, images, or credentials.
