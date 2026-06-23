# nutprog — User Guide (executable)

This guide is for people running the prebuilt **nutprog executable** (named like
`nutprog-<version>-windows-x64.exe`). You do **not** need Python or any developer
tools.

`nutprog` is a small desktop app that finds `.hex` firmware files and flashes
them onto nRF devices using Nordic's `nrfutil`.

---

## 1. Before you start (prerequisites)

| Requirement | Why | Notes |
| --- | --- | --- |
| **Windows 64-bit (10 or 11)** | The executable is built for x64 Windows. | Does **not** run on ARM64 Windows, Linux, or macOS. |
| **`nrfutil` installed and on `PATH`** | nutprog calls `nrfutil` to list and flash devices. | Download from the [nRF Util page](https://www.nordicsemi.com/Products/Development-tools/nRF-Util). |
| **`nrfutil device` command** | Needed for device operations. | nutprog installs it automatically (`nrfutil install device`) the first time, if missing. |
| **J-Link / debug-probe drivers** | The board's debugger must be visible to your PC. | Usually installed with SEGGER J-Link or the development-kit drivers. |

> Browsing and searching for `.hex` files works **without** `nrfutil`.
> Only the actual **flash** step needs it.

---

## 2. Install & run

1. Download the latest `nutprog-<version>-windows-x64.exe` from the project's
   **Releases** page.
2. Put it in a normal, **writable** folder (e.g. your Desktop or
   `Documents\nutprog\`) — **not** `C:\Program Files`. On first run it creates a
   `nutprog.json` settings file next to itself.
3. Double-click the downloaded `.exe`.

### "Windows protected your PC" (SmartScreen)

Because the executable is **not code-signed**, Windows SmartScreen may show a
blue warning the first time you run it:

1. Click **More info**.
2. Click **Run anyway**.

Some antivirus tools may also flag single-file Python executables as a false
positive. If that happens, allow/whitelist the file or download it again from
the official Releases page.

---

## 3. Using the app

1. **Pick a tab:**
   - **Windows** — browse your normal Windows drives (`C:\`, …).
   - **WSL** — browse inside your WSL Linux distribution (requires WSL).
2. **Find firmware:** navigate the tree, use the quick-location buttons
   (`~`, `C:\`, `/home`, …), or type a path. Then either:
   - click **"Search this folder for .hex files"** to list every `.hex` below it
     (pick one from the results), or
   - double-click a `.hex` file directly in the tree.
3. **Flash:** click **Flash** (or double-click the `.hex`).
   - The **Erase** and **Reset** checkboxes control whether the chip is erased
     before and reset after programming (both on by default).
   - If more than one device is connected, you'll be asked which to flash.
   - A console window opens showing the exact `nrfutil` command; it stays open
     until you press a key.

### Keyboard shortcuts in the file browser

| Key | Action |
| --- | --- |
| Up / Down | Move selection |
| Right / Left | Expand / collapse folder |
| Enter | Open folder, or flash the selected `.hex` |
| Backspace | Go up one folder |
| Alt + Left / Right | Back / Forward |
| (type letters) | Jump to a matching name |

---

## 4. The `nutprog.json` file

On first run nutprog writes `nutprog.json` next to the executable. It stores:

- **`board_mapping`** — friendly names for board versions, shown as
  `<sales name> (PCAxxxxx)`. You can edit this to rename boards or add new ones;
  changes take effect next launch.
- **`entries`** — your most recent search folders (the quick buttons).

You can safely delete `nutprog.json`; nutprog recreates it from its built-in
defaults on the next run. If the file can't be written (e.g. a read-only
folder), the app still runs — it just won't remember your history or edits.

---

## 5. Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| "nrfutil … was not found on PATH" | `nrfutil` isn't installed or isn't on `PATH`. Install it; if you installed it while nutprog was open, **close and reopen** nutprog so it sees the updated `PATH`. |
| "No nRF devices were found" | Check the USB cable and that the debug probe drivers are installed. Try `nrfutil device list` in a terminal. |
| Board version shows as `PCAxxxxx` only | That board isn't in `board_mapping`. Add it to `nutprog.json` if you like. |
| SmartScreen blocks the app | Click **More info → Run anyway** (the exe is unsigned). |
| Settings/history not remembered | The folder isn't writable — move the nutprog executable somewhere like your Desktop. |
| WSL tab is empty / errors | WSL isn't installed or has no distro. Use the **Windows** tab instead. |

---

## 6. Configuration (optional)

Environment variables, for advanced setups:

- **`FLASH_NRFUTIL`** — full path to `nrfutil(.exe)` if it isn't on `PATH`.
- **`FLASH_WSL_DISTRO`** — target a specific WSL distribution (e.g.
  `Ubuntu-22.04`). Defaults to your default distro.
