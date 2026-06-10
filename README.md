# nrfutil device program Helper

A small cross-platform (Windows + WSL) desktop app that browses for `.hex`
firmware files and flashes nRF devices using `nrfutil device program`.

1. Browse the filesystem in either **WSL** or **Windows** mode (tabbed).
2. Recursively search a chosen path for `.hex` files, or pick one directly in
   the tree.
3. On **flash**, it lists connected devices with `nrfutil device list`
   (prompting you to choose when more than one is attached) and runs
   `nrfutil device program --firmware <PATH> [--serial-number <SERIAL>]` in a
   visible console window that stays open until you press a key.

## Features

- **WSL / Windows tabs** — the file browser works against the WSL filesystem
  (via `wsl.exe`) or the native Windows filesystem.
- **Quick-location buttons** — one-click jumps (`~`, `/home`, `/`, … in WSL;
  `~`, `C:\`, … in Windows). `~` resolves to the real home directory.
- **Double-click to navigate** — double-click a folder (or the `..` entry) to
  re-root the tree there; double-click a `.hex` file to flash it.
- **Automatic path conversion** — WSL paths are converted to their
  Windows-mounted form (e.g. `\\wsl.localhost\Ubuntu\home\user\build.hex`)
  before being handed to nrfutil.
- **Visible flash terminal** — the exact command is echoed and the window waits
  for a key press before closing.

## How it works

| Step | On Windows | In WSL |
| --- | --- | --- |
| Find `.hex` (WSL mode) | `wsl.exe find <path> -name '*.hex'` | native `pathlib` |
| Convert path | `wsl.exe wslpath -w <path>` | `wslpath -w <path>` |
| List devices | `nrfutil device list` | `nrfutil device list` |
| Flash | `nrfutil device program --firmware <win path> [--serial-number <sn>]` | same |

The environment is auto-detected at runtime
(see `src/nrfutil_program_helper/wsl_utils.py`).

## Requirements

- [`nrfutil`](https://www.nordicsemi.com/Products/Development-tools/nRF-Util) on
  your `PATH`, with the `device` command installed (the app installs it
  automatically via `nrfutil install device` if missing).
- If you install nrfutil while this app (or the terminal/editor that launched
  it) is already open, **fully restart** it so the updated `PATH` is picked up.

## Setup

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# Tkinter ships with the standard Windows Python installer.
python main.py
```

Or simply double-click / run:

```bat
run.bat
```

(`run.ps1` is also provided if PowerShell script execution is enabled.)

### WSL / Linux

```bash
sudo apt install python3-tk   # one-time, Tkinter system dependency
python3 -m venv .venv
source .venv/bin/activate
python main.py
```

Or simply:

```bash
./run.sh
```

## Configuration

- `FLASH_WSL_DISTRO` — target a specific WSL distribution (e.g. `Ubuntu-22.04`).
  Defaults to the WSL default distro.
- `FLASH_NRFUTIL` — full path to the `nrfutil` executable, for non-standard
  installs or when it is not on `PATH`.

## Project layout

```
flash_from_wsl/
├── main.py                       # entry point
├── requirements.txt
├── run.bat                       # Windows launcher (no PowerShell needed)
├── run.ps1                       # Windows launcher (PowerShell)
├── run.sh                        # WSL/Linux launcher
└── src/nrfutil_program_helper/
    ├── __init__.py
    ├── app.py                    # Tkinter UI
    ├── nrf_flasher.py            # reusable nrfutil wrapper
    └── wsl_utils.py              # platform-aware path/listing helpers
```

## Reusing the flasher

`src/nrfutil_program_helper/nrf_flasher.py` is a standalone, UI-agnostic module
with no third-party dependencies. It can be imported elsewhere:

```python
from nrfutil_program_helper import nrf_flasher

devices = nrf_flasher.list_devices()
nrf_flasher.program("C:\\build\\firmware.hex", devices[0].serial_number)
```

