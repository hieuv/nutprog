"""Cross-platform helpers for working with WSL paths from Windows or Linux.

The app needs to do three things regardless of where Python is running:

1. Recursively find ``*.hex`` files under a WSL (Linux) path.
2. Convert a WSL path into the Windows-mounted path
   (e.g. ``\\\\wsl.localhost\\Ubuntu\\home\\user\\build.hex``).
3. Run the Windows ``echo`` command with that converted path.

When running on native Windows we shell out to ``wsl.exe`` to reach the Linux
filesystem and to ``cmd.exe`` for the Windows command. When running inside WSL
we use native tools (``find`` / ``wslpath``) and can still call ``cmd.exe``
because WSL exposes Windows executables on the PATH.
"""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path

# Optional: pin a specific distribution. Empty string -> WSL default distro.
WSL_DISTRO = os.environ.get("FLASH_WSL_DISTRO", "")


def is_windows() -> bool:
    """Return True when running on native Windows (not WSL)."""
    return os.name == "nt"


def is_wsl() -> bool:
    """Return True when running inside a WSL (Linux) environment."""
    if os.name == "nt":
        return False
    release = platform.uname().release.lower()
    return "microsoft" in release or "wsl" in release


def _wsl_prefix() -> list[str]:
    """Command prefix used to run a Linux command from Windows via wsl.exe."""
    cmd = ["wsl.exe"]
    if WSL_DISTRO:
        cmd += ["-d", WSL_DISTRO]
    return cmd


def home_dir() -> str:
    """Return the WSL user's home directory (the value of ``$HOME``).

    ``wsl.exe`` runs commands directly (not via a shell), so a literal ``~`` is
    never expanded; we ask the shell to resolve ``$HOME`` explicitly.
    """
    if is_windows():
        command = _wsl_prefix() + ["sh", "-c", "echo $HOME"]
    else:
        command = ["sh", "-c", "echo $HOME"]
    result = subprocess.run(command, capture_output=True, text=True)
    home = result.stdout.strip()
    return home or "/root"


def list_hex_files(wsl_path: str) -> list[str]:
    """Recursively list ``*.hex`` files under ``wsl_path`` (a Linux path).

    Returns a sorted list of Linux-style paths.
    """
    wsl_path = wsl_path.strip()
    if not wsl_path:
        return []

    if is_windows():
        # Use Linux `find` through wsl.exe so we search the real WSL filesystem.
        command = _wsl_prefix() + [
            "find",
            wsl_path,
            "-type",
            "f",
            "-name",
            "*.hex",
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 and not result.stdout:
            raise RuntimeError(result.stderr.strip() or "wsl find failed")
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        return sorted(lines)

    # Native Linux / WSL: search directly with pathlib.
    base = Path(wsl_path)
    if not base.exists():
        raise RuntimeError(f"Path does not exist: {wsl_path}")
    return sorted(str(p) for p in base.rglob("*.hex") if p.is_file())


def list_dir(wsl_path: str) -> tuple[list[str], list[str]]:
    """List immediate children of a WSL directory.

    Returns ``(dirs, files)`` as two sorted lists of child *names* (not full
    paths). Hidden entries (starting with ``.``) are included except ``.`` and
    ``..``.
    """
    wsl_path = wsl_path.strip() or "/"

    if is_windows():
        # `ls -1ApL`: one per line, append '/' to dirs, show dotfiles,
        # skip . and .., follow symlinks for the type marker.
        command = _wsl_prefix() + ["ls", "-1ApL", "--", wsl_path]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 and not result.stdout:
            raise RuntimeError(result.stderr.strip() or "wsl ls failed")
        entries = [e for e in result.stdout.splitlines() if e.strip()]
    else:
        base = Path(wsl_path)
        if not base.exists():
            raise RuntimeError(f"Path does not exist: {wsl_path}")
        entries = []
        for child in base.iterdir():
            entries.append(child.name + ("/" if child.is_dir() else ""))

    dirs: list[str] = []
    files: list[str] = []
    for entry in entries:
        if entry.endswith("/"):
            dirs.append(entry[:-1])
        else:
            files.append(entry)
    return sorted(dirs), sorted(files)


def join_path(parent: str, name: str) -> str:
    """Join a POSIX parent directory and child name into a WSL path."""
    if parent.endswith("/"):
        return parent + name
    return parent + "/" + name


def to_windows_path(wsl_path: str) -> str:
    """Convert a WSL (Linux) path to its Windows-mounted equivalent."""
    wsl_path = wsl_path.strip()
    if is_windows():
        command = _wsl_prefix() + ["wslpath", "-w", wsl_path]
    else:
        command = ["wslpath", "-w", wsl_path]

    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "wslpath conversion failed")
    return result.stdout.strip()
