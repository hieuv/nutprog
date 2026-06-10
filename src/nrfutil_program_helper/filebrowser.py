"""Reusable Tkinter file-browser widget.

This module is intentionally **self-contained**: it depends only on the Python
standard library (``tkinter`` + ``pathlib``/``os``) and knows nothing about the
nrfutil app it was extracted from. Drop ``filebrowser.py`` into any Tkinter
project to get a lazy-loading directory tree with:

* an editable path/address bar with a Browse button,
* Back / Forward navigation history,
* a clickable breadcrumb bar that stays visible while the tree scrolls,
* configurable "quick location" buttons plus dynamic shortcuts (e.g. history),
* keyboard browsing (Up/Down, Left/Right, Enter, Backspace, Alt+Left/Right),
* type-ahead jumping with a reset timeout and same-letter cycling,
* an optional full-width action button (e.g. "Search this folder").

The widget is filesystem-agnostic: it talks to a :class:`FileSystemBackend`.
A :class:`LocalFileSystem` backend (host OS, via ``pathlib``) is provided. To
browse a remote/virtual filesystem (SSH, WSL via ``wsl.exe``, an archive, …)
implement the five :class:`FileSystemBackend` methods.

Example
-------
::

    import tkinter as tk
    from filebrowser import FileBrowser, LocalFileSystem

    root = tk.Tk()
    browser = FileBrowser(
        root,
        LocalFileSystem(),
        path_label="Path:",
        quick_locations=["~"],
        action_text="Use this folder",
        on_action=lambda path: print("action:", path),
        on_activate=lambda path: print("opened file:", path),
        on_select=lambda path, is_dir: print("selected:", path, is_dir),
    )
    browser.pack(fill="both", expand=True)
    browser.browse()
    root.mainloop()
"""

from __future__ import annotations

import os
import tkinter as tk
from abc import ABC, abstractmethod
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Callable

__all__ = [
    "FileSystemBackend",
    "LocalFileSystem",
    "FileBrowser",
    "Shortcut",
]

#: Default delay (ms) before the type-ahead search buffer resets.
DEFAULT_TYPEAHEAD_TIMEOUT_MS = 800


# --------------------------------------------------------------------------- #
# Filesystem abstraction                                                      #
# --------------------------------------------------------------------------- #
class FileSystemBackend(ABC):
    """Abstract filesystem the browser reads from.

    Implement these five methods to browse any hierarchical namespace. All
    paths are opaque strings in whatever convention the backend uses; the
    browser never parses them itself (it always goes through the backend).
    """

    #: Path used when the address bar is empty (e.g. ``"/"`` or ``"C:\\"``).
    default_root: str = "/"

    @abstractmethod
    def list_dir(self, path: str) -> tuple[list[str], list[str]]:
        """Return ``(dir_names, file_names)`` for the directory at *path*.

        Names are the immediate children (not full paths). Raise an exception
        with a human-readable message if *path* cannot be listed.
        """

    @abstractmethod
    def join(self, parent: str, name: str) -> str:
        """Join child *name* onto directory *parent*, returning a full path."""

    @abstractmethod
    def parent(self, path: str) -> str | None:
        """Return the parent directory of *path*, or ``None`` if it is a root."""

    @abstractmethod
    def home(self) -> str:
        """Return the user's home directory (used by the ``~`` quick button)."""

    @abstractmethod
    def breadcrumb_segments(self, path: str) -> list[tuple[str, str]]:
        """Split *path* into ``(label, full_path)`` ancestor segments.

        The first segment is the filesystem root; the last is *path* itself.
        """


class LocalFileSystem(FileSystemBackend):
    """A :class:`FileSystemBackend` for the host OS, backed by ``pathlib``."""

    def __init__(self, default_root: str | None = None) -> None:
        if default_root is None:
            anchor = Path.home().anchor  # e.g. "C:\\" on Windows, "/" on POSIX
            default_root = anchor or "/"
        self.default_root = default_root

    def list_dir(self, path: str) -> tuple[list[str], list[str]]:
        base = Path(path)
        if not base.exists():
            raise RuntimeError(f"Path does not exist: {path}")
        dirs: list[str] = []
        files: list[str] = []
        for child in base.iterdir():
            try:
                is_dir = child.is_dir()
            except OSError:
                continue  # skip entries we cannot stat (permissions, etc.)
            (dirs if is_dir else files).append(child.name)
        return sorted(dirs, key=str.lower), sorted(files, key=str.lower)

    def join(self, parent: str, name: str) -> str:
        return str(Path(parent) / name)

    def parent(self, path: str) -> str | None:
        p = Path(path)
        if p.parent == p:  # already a root like "C:\" or "/"
            return None
        return str(p.parent)

    def home(self) -> str:
        return str(Path.home())

    def breadcrumb_segments(self, path: str) -> list[tuple[str, str]]:
        return _breadcrumb_segments(path)


def _is_windows_style(path: str) -> bool:
    """Heuristic: does *path* look like a Windows path (drive or backslash)?"""
    return bool(os.path.splitdrive(path)[0]) or "\\" in path


def _breadcrumb_segments(path: str) -> list[tuple[str, str]]:
    """Generic breadcrumb splitter handling both Windows and POSIX paths."""
    if _is_windows_style(path):
        norm = path.replace("/", "\\").rstrip("\\")
        parts = norm.split("\\")
        if not parts or not parts[0]:
            return [("\\", "\\")]
        drive = parts[0] + "\\"  # e.g. "C:\"
        segments = [(drive, drive)]
        acc = parts[0]
        for name in parts[1:]:
            if not name:
                continue
            acc = acc + "\\" + name
            segments.append((name, acc))
        return segments
    # POSIX: always start from root "/".
    segments = [("/", "/")]
    acc = ""
    for name in path.strip("/").split("/"):
        if not name:
            continue
        acc = acc + "/" + name
        segments.append((name, acc))
    return segments


# --------------------------------------------------------------------------- #
# Small UI helpers                                                            #
# --------------------------------------------------------------------------- #
class Shortcut:
    """A dynamic quick-access button: a *label*, target *path*, and tooltip."""

    __slots__ = ("label", "path", "tooltip")

    def __init__(self, label: str, path: str, tooltip: str | None = None) -> None:
        self.label = label
        self.path = path
        self.tooltip = tooltip or path


class _Tooltip:
    """Minimal hover tooltip for a widget."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self._widget = widget
        self._text = text
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event: object) -> None:
        if self._tip is not None:
            return
        x = self._widget.winfo_rootx() + 10
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
        self._tip = tk.Toplevel(self._widget)
        self._tip.wm_overrideredirect(True)
        self._tip.wm_geometry(f"+{x}+{y}")
        tk.Label(
            self._tip,
            text=self._text,
            background="#ffffe0",
            relief="solid",
            borderwidth=1,
            padx=4,
            pady=2,
        ).pack()

    def _hide(self, _event: object) -> None:
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


def shorten_path(path: str, max_len: int = 24) -> str:
    """Shorten *path* for display, keeping the trailing (most useful) part.

    Long paths collapse to ``…/parent/leaf`` form so buttons stay compact.
    """
    if len(path) <= max_len:
        return path
    parts = path.replace("\\", "/").rstrip("/").split("/")
    tail = "/".join(parts[-2:]) if len(parts) >= 2 else parts[-1]
    short = "…/" + tail
    if len(short) > max_len:
        short = "…" + tail[-(max_len - 1):]
    return short


# --------------------------------------------------------------------------- #
# The browser widget                                                          #
# --------------------------------------------------------------------------- #
class FileBrowser(ttk.Frame):
    """A self-contained, lazy-loading directory tree with navigation chrome.

    Parameters
    ----------
    master:
        The parent widget.
    backend:
        A :class:`FileSystemBackend` providing directory listings.
    path_label:
        Text shown before the address bar (e.g. ``"Path:"``).
    quick_locations:
        Static quick-jump paths shown as buttons. The special value ``"~"`` is
        resolved to :meth:`FileSystemBackend.home` when clicked.
    initial_path:
        Path to display first; defaults to ``backend.default_root``.
    action_text / on_action:
        If both are given, a full-width button labelled *action_text* is shown
        at the bottom; clicking it calls ``on_action(current_address)``.
    on_activate:
        Called with a file's path when it is activated (double-click / Enter).
        Directory activation is handled internally (re-roots the tree).
    on_select:
        Called with ``(path, is_dir)`` whenever the tree selection changes.
    typeahead_timeout_ms:
        Idle time before the type-ahead buffer resets.
    """

    def __init__(
        self,
        master: tk.Misc,
        backend: FileSystemBackend,
        *,
        path_label: str = "Path:",
        quick_locations: list[str] | tuple[str, ...] = (),
        initial_path: str | None = None,
        action_text: str | None = None,
        on_action: Callable[[str], None] | None = None,
        on_activate: Callable[[str], None] | None = None,
        on_select: Callable[[str, bool], None] | None = None,
        typeahead_timeout_ms: int = DEFAULT_TYPEAHEAD_TIMEOUT_MS,
    ) -> None:
        super().__init__(master)
        self.backend = backend
        self._path_label_text = path_label
        self._quick_locations = list(quick_locations)
        self._shortcuts: list[Shortcut] = []
        self._action_text = action_text
        self._on_action = on_action
        self._on_activate = on_activate
        self._on_select = on_select
        self._typeahead_timeout_ms = typeahead_timeout_ms

        # Navigation state.
        self._back_stack: list[str] = []
        self._forward_stack: list[str] = []
        self._current_root: str | None = None

        # Type-ahead state.
        self._typeahead_buffer = ""
        self._typeahead_after: str | None = None

        self._build()
        self.browse(initial_path or backend.default_root, record_history=False)

    # ----- construction ----------------------------------------------------
    def _build(self) -> None:
        # Address row: Back / Forward / label / entry / Browse.
        top = ttk.Frame(self)
        top.pack(side="top", fill="x", padx=2, pady=(2, 0))
        self._back_button = ttk.Button(
            top, text="\u2190 Back", width=8,
            command=self.go_back, state="disabled",
        )
        self._back_button.pack(side="left", padx=(0, 2))
        self._forward_button = ttk.Button(
            top, text="Forward \u2192", width=10,
            command=self.go_forward, state="disabled",
        )
        self._forward_button.pack(side="left", padx=(0, 6))
        ttk.Label(top, text=self._path_label_text).pack(side="left")
        self.path_entry = ttk.Entry(top)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self.path_entry.bind("<Return>", lambda _e: self.browse())
        ttk.Button(top, text="Browse", command=self.browse).pack(side="left")

        # Quick-location buttons (rebuilt when shortcuts change).
        self._quick_frame = ttk.Frame(self)
        self._quick_frame.pack(side="top", fill="x", padx=2, pady=(4, 0))

        # Breadcrumb bar (stays visible above the scrolling tree).
        self._crumb_frame = ttk.Frame(self)
        self._crumb_frame.pack(side="top", fill="x", padx=2, pady=(2, 0))

        # Optional full-width action button at the very bottom.
        if self._action_text and self._on_action is not None:
            ttk.Button(
                self, text=self._action_text, command=self._fire_action
            ).pack(side="bottom", fill="x", padx=2, pady=(4, 2))

        # The tree itself.
        self.tree = ttk.Treeview(self, show="tree", selectmode="browse")
        tree_scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        tree_scroll.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", self._on_tree_double)
        self.tree.bind("<Return>", self._on_tree_return)
        self.tree.bind("<KP_Enter>", self._on_tree_return)
        self.tree.bind("<BackSpace>", self._on_tree_backspace)
        self.tree.bind("<Alt-Left>", lambda _e: (self.go_back(), "break")[1])
        self.tree.bind("<Alt-Right>", lambda _e: (self.go_forward(), "break")[1])
        self.tree.bind("<Key>", self._on_tree_key)

        self._rebuild_quick_buttons()

    # ----- public API ------------------------------------------------------
    def current_address(self) -> str:
        """Return the current text in the address bar (stripped)."""
        return self.path_entry.get().strip()

    def current_root(self) -> str | None:
        """Return the folder the tree is currently rooted at."""
        return self._current_root

    def selected_path(self) -> str | None:
        """Return the path of the currently-selected tree node, if any."""
        iid = self.tree.focus()
        return self._node_path(iid) or None

    def set_shortcuts(self, shortcuts: list[Shortcut]) -> None:
        """Replace the dynamic shortcut buttons (e.g. recent-folder history)."""
        self._shortcuts = list(shortcuts)
        self._rebuild_quick_buttons()

    def focus_tree(self) -> None:
        """Give keyboard focus to the tree."""
        self.tree.focus_set()

    def browse(self, path: str | None = None, *, record_history: bool = True) -> None:
        """(Re)load the tree rooted at *path* (or the address bar's content).

        When *record_history* is true and the root changes, the previous root
        is pushed onto the Back stack.
        """
        root_path = (path if path is not None else self.path_entry.get()).strip()
        if not root_path:
            root_path = self.backend.default_root
        if path is not None:
            self.path_entry.delete(0, "end")
            self.path_entry.insert(0, root_path)

        previous = self._current_root
        if record_history and previous is not None and previous != root_path:
            self._back_stack.append(previous)
            self._forward_stack.clear()  # a new navigation invalidates forward
        self._current_root = root_path
        self._update_nav_buttons()

        tree = self.tree
        # Clear selection/focus first so deleting items cannot fire a
        # <<TreeviewSelect>> on a stale (about-to-be-deleted) item.
        tree.selection_remove(tree.selection())
        tree.focus("")
        tree.delete(*tree.get_children())

        # A ".." row at the top to step up one level (when not at a root).
        parent = self.backend.parent(root_path)
        if parent is not None:
            tree.insert(
                "", "end", text=f".. ({parent})", values=(parent,), tags=("updir",)
            )

        iid = tree.insert(
            "", "end", text=root_path, values=(root_path,), tags=("dir",)
        )
        try:
            self._load_children(iid)
            tree.item(iid, open=True)
        except Exception as exc:  # noqa: BLE001 - surface to the user
            messagebox.showerror("Browse failed", str(exc))
        self._update_breadcrumb(root_path)

        # Focus the tree and select the root so keys work immediately.
        tree.focus_set()
        tree.focus(iid)
        tree.selection_set(iid)
        tree.see(iid)

    def go_back(self) -> None:
        """Return to the previous folder on the Back stack."""
        if not self._back_stack:
            return
        if self._current_root is not None:
            self._forward_stack.append(self._current_root)
        self.browse(self._back_stack.pop(), record_history=False)

    def go_forward(self) -> None:
        """Re-apply a folder undone by Back, from the Forward stack."""
        if not self._forward_stack:
            return
        if self._current_root is not None:
            self._back_stack.append(self._current_root)
        self.browse(self._forward_stack.pop(), record_history=False)

    # ----- quick buttons / breadcrumb --------------------------------------
    def _rebuild_quick_buttons(self) -> None:
        for child in self._quick_frame.winfo_children():
            child.destroy()
        if not self._quick_locations and not self._shortcuts:
            return
        ttk.Label(self._quick_frame, text="Go to:").pack(side="left", padx=(0, 4))
        for location in self._quick_locations:
            ttk.Button(
                self._quick_frame,
                text=location,
                width=max(3, len(location) + 1),
                command=lambda loc=location: self._goto(loc),
            ).pack(side="left", padx=2)
        for shortcut in self._shortcuts:
            button = ttk.Button(
                self._quick_frame,
                text=shortcut.label,
                command=lambda loc=shortcut.path: self._goto(loc),
            )
            button.pack(side="left", padx=(8, 2))
            _Tooltip(button, shortcut.tooltip)

    def _goto(self, location: str) -> None:
        if location == "~":
            try:
                location = self.backend.home()
            except Exception as exc:  # noqa: BLE001 - surface to the user
                messagebox.showerror("Go to failed", str(exc))
                return
        self.browse(location)

    def _update_breadcrumb(self, root_path: str) -> None:
        for child in self._crumb_frame.winfo_children():
            child.destroy()
        ttk.Label(self._crumb_frame, text="In:").pack(side="left", padx=(0, 4))
        for label, full in self.backend.breadcrumb_segments(root_path):
            ttk.Button(
                self._crumb_frame,
                text=label,
                width=max(2, len(label) + 1),
                command=lambda p=full: self.browse(p),
            ).pack(side="left", padx=1)

    def _update_nav_buttons(self) -> None:
        self._back_button.configure(
            state="normal" if self._back_stack else "disabled"
        )
        self._forward_button.configure(
            state="normal" if self._forward_stack else "disabled"
        )

    # ----- tree population -------------------------------------------------
    def _node_path(self, iid: str) -> str:
        values = self.tree.item(iid, "values")
        return values[0] if values else ""

    def _load_children(self, iid: str) -> None:
        """Populate the children of a tree node, once."""
        if "loaded" in self.tree.item(iid, "tags"):
            return
        path = self._node_path(iid)
        dirs, files = self.backend.list_dir(path)
        for name in dirs:
            child = self.tree.insert(
                iid, "end", text=name + "/",
                values=(self.backend.join(path, name),), tags=("dir",),
            )
            # Placeholder so the expand arrow appears; replaced on open.
            self.tree.insert(child, "end", text="\u2026", values=("",))
        for name in files:
            self.tree.insert(
                iid, "end", text=name, values=(self.backend.join(path, name),)
            )
        existing = tuple(t for t in self.tree.item(iid, "tags") if t != "loaded")
        self.tree.item(iid, tags=existing + ("loaded",))

    def _on_tree_open(self, event: object) -> None:
        tree = event.widget  # type: ignore[attr-defined]
        iid = tree.focus()
        if not iid or "loaded" in tree.item(iid, "tags"):
            return
        for child in tree.get_children(iid):
            tree.delete(child)
        try:
            self._load_children(iid)
        except Exception:  # noqa: BLE001 - a single bad folder shouldn't crash
            pass

    def _on_tree_select(self, event: object) -> None:
        tree = event.widget  # type: ignore[attr-defined]
        iid = tree.focus()
        path = self._node_path(iid)
        if not path:
            return
        # Mirror the selected node's path into the address bar.
        self.path_entry.delete(0, "end")
        self.path_entry.insert(0, path)
        if self._on_select is not None:
            tags = tree.item(iid, "tags")
            is_dir = "dir" in tags or "updir" in tags
            self._on_select(path, is_dir)

    def _on_tree_double(self, event: object) -> str:
        tree = event.widget  # type: ignore[attr-defined]
        # Return "break" so Tk's built-in double-click handler doesn't also run
        # expand/collapse on items we may have just rebuilt during a re-root.
        self._activate_node(tree.focus())
        return "break"

    def _activate_node(self, iid: str) -> None:
        tags = self.tree.item(iid, "tags")
        path = self._node_path(iid)
        if not path:
            return
        if "updir" in tags or "dir" in tags:
            self.browse(path)  # open folder = re-root
            return
        if self._on_activate is not None:
            self._on_activate(path)

    def _on_tree_return(self, event: object) -> str:
        tree = event.widget  # type: ignore[attr-defined]
        self._activate_node(tree.focus())
        return "break"

    def _on_tree_backspace(self, _event: object) -> str:
        parent = self.backend.parent(self._current_root) if self._current_root else None
        if parent is not None:
            self.browse(parent)
        return "break"

    # ----- type-ahead ------------------------------------------------------
    def _on_tree_key(self, event: object) -> str | None:
        char = getattr(event, "char", "")
        if not char or not char.isprintable() or char in (" ", "\t"):
            return None  # let non-text keys (arrows, Enter, …) behave normally

        tree = event.widget  # type: ignore[attr-defined]
        if self._typeahead_after is not None:
            self.after_cancel(self._typeahead_after)
        same_letter = self._typeahead_buffer == char
        self._typeahead_buffer += char.lower()
        self._typeahead_after = self.after(
            self._typeahead_timeout_ms, self._reset_typeahead
        )

        match = self._find_typeahead_match(tree, self._typeahead_buffer)
        # Fallback: a growing prefix that matches nothing should still let a
        # single fresh keystroke jump/cycle.
        if match is None and len(self._typeahead_buffer) > 1:
            self._typeahead_buffer = char.lower()
            match = self._find_typeahead_match(tree, self._typeahead_buffer)

        if match is not None:
            cycle = same_letter and len(self._typeahead_buffer) == 1
            target = self._next_typeahead_row(tree, match, cycle)
            tree.selection_set(target)
            tree.focus(target)
            tree.see(target)
        return "break"

    def _reset_typeahead(self) -> None:
        self._typeahead_buffer = ""
        self._typeahead_after = None

    def _find_typeahead_match(
        self, tree: ttk.Treeview, prefix: str
    ) -> list[str] | None:
        matches = [
            iid
            for iid in self._browsable_rows(tree)
            if tree.item(iid, "text").lower().lstrip().startswith(prefix)
        ]
        return matches or None

    def _browsable_rows(self, tree: ttk.Treeview) -> list[str]:
        """All currently-visible content rows, depth-first, skipping ``..``."""
        rows: list[str] = []

        def walk(parent: str) -> None:
            for iid in tree.get_children(parent):
                if "updir" in tree.item(iid, "tags"):
                    continue
                rows.append(iid)
                if tree.item(iid, "open") and tree.get_children(iid):
                    walk(iid)

        walk("")
        return rows

    def _next_typeahead_row(
        self, tree: ttk.Treeview, matches: list[str], cycle: bool
    ) -> str:
        if cycle and len(matches) > 1:
            current = tree.focus()
            if current in matches:
                return matches[(matches.index(current) + 1) % len(matches)]
        return matches[0]

    # ----- internal --------------------------------------------------------
    def _fire_action(self) -> None:
        if self._on_action is not None:
            self._on_action(self.current_address())
