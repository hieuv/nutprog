"""nrf_flasher: a small, self-contained wrapper around the ``nrfutil device`` CLI.

This module is intentionally **UI-agnostic** and has **no third-party
dependencies**, so it can be reused from any Python project (scripts, other
GUIs, CI jobs, ...). It only shells out to the ``nrfutil`` executable.

Capabilities
------------
* :func:`list_devices` - run ``nrfutil device list`` and parse the output into
  structured :class:`Device` objects.
* :func:`ensure_device_command` / :func:`install_device_command` - detect the
  *"command `device` not found"* error and run ``nrfutil install device``.
* :func:`build_program_command` - build the ``nrfutil device program`` argument
  list (pure, no side effects - handy for tests / logging).
* :func:`program` - run a flash non-interactively and return the result.
* :func:`flash_in_terminal` - open a **visible console window** that prints the
  exact command, runs it, and waits for a key press before closing.

Configuration
-------------
The name of the executable is taken from the ``FLASH_NRFUTIL`` environment
variable and defaults to ``"nrfutil"``. When driving the *Windows* ``nrfutil``
from inside WSL, set ``FLASH_NRFUTIL=nrfutil.exe``.

Notes
-----
* The real nrfutil flag is ``--serial-number`` (with a hyphen).
* :func:`flash_in_terminal` always launches a **Windows** console (via
  ``cmd.exe``), because nrfutil and the attached debug probe live on the Windows
  host. It works both on native Windows and from within WSL.
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

#: Executable used for every nrfutil invocation. Override with ``FLASH_NRFUTIL``.
NRFUTIL = os.environ.get("FLASH_NRFUTIL", "nrfutil")


def _resolve_executable() -> str:
    """Return the full path to the nrfutil executable.

    On Windows, :mod:`subprocess` (via ``CreateProcess``) only auto-appends
    ``.exe`` and will *not* find ``.cmd``/``.bat`` shims that are perfectly
    visible on ``PATH``. :func:`shutil.which` honours ``PATHEXT`` and resolves
    all of those, so we resolve to an absolute path up front. If resolution
    fails we fall back to the bare name and let subprocess try.
    """
    return shutil.which(NRFUTIL) or NRFUTIL

# Keys emitted by ``nrfutil device list`` for each device block.
_KNOWN_KEYS = ("Product", "Board version", "Ports", "Traits")

# Matches the "Error: nrfutil command `device` not found." message.
_DEVICE_MISSING_RE = re.compile(r"command\s*`?device`?\s*not\s*found", re.IGNORECASE)

#: CSV file mapping a PCA board number to its sales name. Each row is
#: ``PCAxxxxx,<human-readable sales name>``. Users can edit this file to add new
#: boards without touching the code. When running as a frozen executable, a copy
#: placed next to the .exe takes precedence over the bundled one, so end users
#: can update it without a rebuild.
_BOARD_MAPPING_FILE = "dk_mapping.csv"

#: Matches a PCA board number (e.g. ``PCA10056``) anywhere in a string.
_PCA_RE = re.compile(r"PCA\d+", re.IGNORECASE)


def _board_mapping_candidates() -> list[Path]:
    """Return the paths to search for the board-mapping CSV, in priority order."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        # 1) User-editable copy next to the executable.
        candidates.append(Path(sys.executable).resolve().parent / _BOARD_MAPPING_FILE)
    # 2) The copy shipped alongside this module (source tree or PyInstaller bundle).
    candidates.append(Path(__file__).with_name(_BOARD_MAPPING_FILE))
    return candidates


@lru_cache(maxsize=1)
def _load_board_mapping() -> dict[str, str]:
    """Load the ``PCAxxxxx -> sales name`` mapping from :data:`_BOARD_MAPPING_FILE`.

    Returns an empty mapping if the file is missing or unreadable, so a missing
    CSV simply means "no friendly names" rather than a crash.
    """
    mapping: dict[str, str] = {}
    for path in _board_mapping_candidates():
        try:
            with open(path, newline="", encoding="utf-8") as handle:
                for row in csv.reader(handle):
                    if len(row) >= 2 and row[0].strip():
                        mapping[row[0].strip().upper()] = row[1].strip()
            return mapping  # first readable file wins
        except OSError:
            continue  # try the next candidate
    return mapping  # nothing readable; callers fall back to the raw value



def format_board_version(board_version: str) -> str:
    """Return ``<sales name> (PCAxxxxx)`` when the board is known, else as-is.

    The PCA number is extracted from *board_version* and looked up in
    :func:`_load_board_mapping`. If there is no match (unknown board or missing
    CSV), the original *board_version* string is returned unchanged.
    """
    if not board_version:
        return board_version
    match = _PCA_RE.search(board_version)
    if match:
        pca = match.group(0).upper()
        name = _load_board_mapping().get(pca)
        if name:
            return f"{name} ({pca})"
    return board_version



# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
class NrfutilError(RuntimeError):
    """Base class for all nrfutil-related failures."""


class NrfutilNotFound(NrfutilError):
    """The ``nrfutil`` executable itself could not be found on ``PATH``."""


class DeviceCommandMissing(NrfutilError):
    """The ``device`` sub-command is not installed (run ``nrfutil install device``)."""


#: Message shown when the executable cannot be found. It calls out the most
#: common cause: nrfutil was installed *after* the current process (e.g. the
#: editor/terminal) started, so the process still has a stale PATH.
_NOT_FOUND_MESSAGE = (
    "'{name}' was not found on PATH.\n"
    "  - If you just installed nrfutil, fully restart this application (close "
    "all windows/terminals) so it picks up the updated PATH.\n"
    "  - Otherwise install nrfutil, or set the FLASH_NRFUTIL environment "
    "variable to the full path of nrfutil(.exe)."
)


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass
class Device:
    """A single board reported by ``nrfutil device list``."""

    serial_number: str
    product: str = ""
    board_version: str = ""
    ports: list[str] = field(default_factory=list)
    traits: list[str] = field(default_factory=list)
    raw: str = ""

    def describe(self) -> str:
        """Return a compact human-readable one-liner for this device."""
        parts = [self.serial_number]
        if self.product:
            parts.append(self.product)
        if self.board_version:
            parts.append(format_board_version(self.board_version))
        if self.ports:
            parts.append("ports: " + ", ".join(self.ports))
        return " | ".join(parts)


# --------------------------------------------------------------------------- #
# Low-level command runner
# --------------------------------------------------------------------------- #
def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ``nrfutil`` with *args*, capturing text output.

    Raises :class:`NrfutilNotFound` if the executable is missing.
    """
    executable = _resolve_executable()
    try:
        return subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise NrfutilNotFound(_NOT_FOUND_MESSAGE.format(name=NRFUTIL)) from exc


def _is_device_missing(output: str) -> bool:
    """True if *output* contains the 'device command not found' error."""
    return bool(_DEVICE_MISSING_RE.search(output))


# --------------------------------------------------------------------------- #
# device sub-command management
# --------------------------------------------------------------------------- #
def install_device_command() -> subprocess.CompletedProcess[str]:
    """Run ``nrfutil install device``.

    Raises :class:`NrfutilError` on failure.
    """
    proc = _run(["install", "device"])
    if proc.returncode != 0:
        raise NrfutilError(
            proc.stderr.strip()
            or proc.stdout.strip()
            or "nrfutil install device failed"
        )
    return proc


def ensure_device_command(auto_install: bool = True) -> None:
    """Make sure the ``device`` sub-command is available.

    If it is missing and *auto_install* is True, ``nrfutil install device`` is
    run automatically. Otherwise :class:`DeviceCommandMissing` is raised.
    """
    proc = _run(["device", "--help"])
    combined = f"{proc.stdout}\n{proc.stderr}"
    if _is_device_missing(combined):
        if not auto_install:
            raise DeviceCommandMissing(combined.strip())
        install_device_command()


# --------------------------------------------------------------------------- #
# Listing / parsing devices
# --------------------------------------------------------------------------- #
def parse_device_list(text: str) -> list[Device]:
    """Parse the raw stdout of ``nrfutil device list`` into :class:`Device`\\ s.

    This is a pure function (no subprocess), which makes it easy to unit-test.
    """
    devices: list[Device] = []
    # Device blocks are separated by blank lines; the trailing
    # "Supported devices found: N" line forms its own block and is skipped.
    blocks = re.split(r"\n\s*\n", text.strip())
    for block in blocks:
        lines = block.splitlines()
        if not lines:
            continue
        first = lines[0].strip()
        if not first.isdigit():
            continue  # not a device block (e.g. the summary line)

        dev = Device(serial_number=first, raw=block)
        current_key: str | None = None
        for line in lines[1:]:
            stripped = line.strip()
            if not stripped:
                continue

            matched = next(
                (key for key in _KNOWN_KEYS if stripped.startswith(key)), None
            )
            if matched:
                current_key = matched
                value = stripped[len(matched):].strip()
                if matched == "Product":
                    dev.product = value
                elif matched == "Board version":
                    dev.board_version = value
                elif matched == "Ports" and value:
                    dev.ports.append(value)
                elif matched == "Traits":
                    dev.traits = _split_csv(value)
            else:
                # Continuation line (e.g. extra "Ports" rows).
                if current_key == "Ports":
                    dev.ports.append(stripped)
                elif current_key == "Traits":
                    dev.traits.extend(_split_csv(stripped))
        devices.append(dev)
    return devices


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def list_devices(auto_install: bool = True) -> list[Device]:
    """Return the list of connected devices.

    Runs ``nrfutil device list``. If the ``device`` sub-command is missing it is
    installed first (when *auto_install* is True) and the listing is retried.
    """
    proc = _run(["device", "list"])
    combined = f"{proc.stdout}\n{proc.stderr}"

    if _is_device_missing(combined):
        if not auto_install:
            raise DeviceCommandMissing(combined.strip())
        install_device_command()
        proc = _run(["device", "list"])
        combined = f"{proc.stdout}\n{proc.stderr}"
        if _is_device_missing(combined):
            raise DeviceCommandMissing(
                "`device` command still unavailable after install."
            )

    devices = parse_device_list(proc.stdout)
    if not devices and proc.returncode != 0:
        raise NrfutilError(combined.strip() or "nrfutil device list failed")
    return devices


# --------------------------------------------------------------------------- #
# Flashing
# --------------------------------------------------------------------------- #
def build_program_command(
    firmware_path: str,
    serial_number: str | None = None,
    erase_all: bool = False,
) -> list[str]:
    """Build the ``nrfutil device program`` argument list.

    *serial_number* is required when more than one device is connected. When
    *erase_all* is True, ``--options chip_erase_mode=ERASE_ALL`` is added to
    erase the whole chip before programming.
    """
    command = [NRFUTIL, "device", "program", "--firmware", firmware_path]
    if erase_all:
        command += ["--options", "chip_erase_mode=ERASE_ALL"]
    if serial_number:
        command += ["--serial-number", str(serial_number)]
    return command


def build_reset_command(serial_number: str | None = None) -> list[str]:
    """Build the ``nrfutil device reset`` argument list."""
    command = [NRFUTIL, "device", "reset"]
    if serial_number:
        command += ["--serial-number", str(serial_number)]
    return command


def program(
    firmware_path: str,
    serial_number: str | None = None,
    erase_all: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Flash *firmware_path* non-interactively and return the completed process."""
    command = build_program_command(firmware_path, serial_number, erase_all)
    # Resolve the executable (handles .cmd/.bat shims) for the direct call.
    command[0] = _resolve_executable()
    try:
        return subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise NrfutilNotFound(_NOT_FOUND_MESSAGE.format(name=NRFUTIL)) from exc


def flash_in_terminal(
    firmware_path: str,
    serial_number: str | None = None,
    erase: bool = False,
    reset: bool = False,
    title: str = "nrfutil flash",
) -> str:
    """Open a visible console window, run the flash command(s), and wait for a key.

    Runs ``nrfutil device program`` (optionally with ``--options ERASE_ALL`` when
    *erase* is set), then, when *reset* is set and the flash succeeded,
    ``nrfutil device reset``. The window prints each **exact** command before
    executing it, shows the exit code, and stays open until the user presses a
    key. A native **Windows** console is used (via ``cmd.exe``) so this works on
    Windows and from WSL.

    Returns the command line(s) that were launched (for logging).
    """
    commands = [build_program_command(firmware_path, serial_number, erase)]
    if reset:
        commands.append(build_reset_command(serial_number))

    command_lines = [
        " ".join(_quote_win(arg) for arg in cmd) for cmd in commands
    ]
    batch_path = _write_flash_batch(command_lines, title)
    _launch_windows_console(batch_path)
    return "\n".join(command_lines)



def _quote_win(arg: str) -> str:
    """Quote an argument for a Windows command line if needed."""
    if arg and not any(ch in arg for ch in ' \t"'):
        return arg
    return '"' + arg.replace('"', '""') + '"'


def _write_flash_batch(command_lines: list[str], title: str) -> str:
    """Write a temporary .bat that echoes, runs each command, and pauses.

    The batch file echoes every command first, so the user can always see what
    is being executed even though it runs from a temporary file. Commands run in
    order and stop early if one fails (so e.g. a reset is skipped after a failed
    flash). Returns the path to the batch file.
    """
    bar = "=" * 63
    lines = [
        "@echo off",
        f"title {title}",
        f"echo {bar}",
        "echo  Commands to run:",
    ]
    for command_line in command_lines:
        lines.append(f"echo     {command_line}")
    lines.append(f"echo {bar}")
    lines.append("echo.")

    for command_line in command_lines:
        lines.append(f"echo Running: {command_line}")
        lines.append(command_line)
        lines.append("if errorlevel 1 goto :failed")
        lines.append("echo.")

    lines += [
        "echo [Done - all commands succeeded]",
        "goto :end",
        ":failed",
        "echo.",
        "echo [A command failed - exit code %ERRORLEVEL%]",
        ":end",
        "echo.",
        "echo Press any key to close this window . . .",
        "pause >nul",
    ]
    content = "\r\n".join(lines) + "\r\n"

    fd, path = tempfile.mkstemp(prefix="nrf_flash_", suffix=".bat")
    with os.fdopen(fd, "w", encoding="ascii", errors="replace", newline="") as handle:
        handle.write(content)
    return path


def _launch_windows_console(batch_path: str) -> None:
    """Launch *batch_path* in a new, independent Windows console window."""
    if os.name == "nt":
        # cmd /c start "" cmd /c <bat>  -> opens a fresh console window.
        subprocess.Popen(
            ["cmd", "/c", "start", "", "cmd", "/c", batch_path],
            close_fds=True,
        )
    else:
        # From WSL: reach the Windows shell and pass the Windows-style path.
        win_path = _wsl_to_windows_path(batch_path)
        subprocess.Popen(
            ["cmd.exe", "/c", "start", "", "cmd.exe", "/c", win_path],
            close_fds=True,
        )


def _wsl_to_windows_path(posix_path: str) -> str:
    """Convert a WSL path to a Windows path using ``wslpath`` (WSL only)."""
    result = subprocess.run(
        ["wslpath", "-w", posix_path], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise NrfutilError(result.stderr.strip() or "wslpath conversion failed")
    return result.stdout.strip()
