# UHub Bridge — Optional Chrome Extension Setup

Use this **free** companion extension if you complete UWorld blocks in regular Google Chrome instead of inside Anki. *(No Chrome Web Store install needed — takes ~30 seconds.)*

![Install UHub Bridge in Chrome](docs/screenshots/screenshot_6_chrome_install.png)

## 1. Download & Unzip

1. Open [GitHub Releases (Latest)](https://github.com/black8sheep/study-hub-for-uworld/releases/latest) and scroll to **Assets**.
2. Download **`study_hub_chrome_extension.zip`**.
3. Unzip it somewhere permanent (don't delete the folder afterward — Chrome loads it directly from there):
   - **macOS:** Double-click the `.zip` file.
   - **Windows:** Right-click → **Extract All…**

## 2. Load in Google Chrome

1. Paste **`chrome://extensions`** into Chrome's address bar and press **Enter**.
2. Toggle **Developer mode** **ON** (top-right corner).
3. Click **Load unpacked** (top-left).
4. Select the unzipped folder containing `manifest.json`.
5. Click the puzzle icon 🧩 in Chrome's toolbar and **pin `UHub Bridge`** for one-click access.

## 3. Send a Finished UWorld Block to Anki

1. Make sure **Anki** is open with **UHub** installed (`1774917853`).
2. In Chrome, open your finished UWorld **Test Results** page (or active test tab).
3. Click the **UHub Bridge** icon — you should see `● Connected to Anki`.
4. Choose **All** or **Incorrect**, optionally rename the deck, and click **Send to Anki**.

> **Don't want to install the extension?** On any browser (Chrome, Safari, Arc, Firefox), click **Question List** on UWorld's Test Results page, copy the QIDs, and open **Anki → `Tools → UHub → Convert UWorld Set to Deck…`**.

## Troubleshooting

- **"Open Anki to connect":** Keep Anki open and confirm **Enable local Chrome Extension bridge** is checked under **Anki → `Tools → UHub → Settings…` → `Decks`**.
- **No QIDs detected:** Open the **Test Results** tab (not **Test Analysis**) and make sure `Show:` is set to **All**, or click **`↻`** in the popup to re-scan.
- **Port conflict / pairing token:** You can change the local port (default `47683`) or set an optional pairing token in **UHub Settings → `Decks`** and under **Connection Settings** in the Chrome popup.
- **Updating later:** Download the newest `.zip`, replace the folder's files, and click **`↻`** on **UHub Bridge** in `chrome://extensions`.

## Privacy & Security

- Connects strictly to **`127.0.0.1`** (your own computer — never exposed to the network).
- Reads **only numeric Question IDs**, optional **correct/incorrect** status, and optional test ID/name.
- Never reads, copies, or stores UWorld question stems, answer choices, explanations, images, or credentials.
