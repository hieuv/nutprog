"""Tkinter UI to browse for .hex files (WSL or Windows) and flash nRF devices."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from . import nrf_flasher, wsl_utils
from .nrf_flasher import Device

#: Browser modes shown as tabs.
MODE_WSL = "WSL"
MODE_WINDOWS = "Windows"

#: Quick-jump locations offered per mode. The ``~`` entry is resolved to the
#: real home directory at click time (see :meth:`FlashApp._goto`).
QUICK_LOCATIONS = {
    MODE_WSL: ["~", "/home", "/", "/mnt", "/tmp", "/opt"],
    MODE_WINDOWS: ["~", "C:\\", "C:\\work"],
}


class FlashApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("nrfutil device program Helper")
        self.geometry("680x560")
        self.minsize(520, 440)

        self._selected = tk.StringVar(value="")
        # Per-mode browser trees, populated in _build_ui.
        self._trees: dict[str, ttk.Treeview] = {}
        self._build_ui()

    # ----- UI construction -------------------------------------------------
    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 6}

        # Path entry row
        top = ttk.Frame(self)
        top.pack(fill="x", **pad)

        self.path_label = ttk.Label(top, text="WSL path:")
        self.path_label.pack(side="left")
        self.path_entry = ttk.Entry(top)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self.path_entry.insert(0, "/home")
        self.path_entry.bind("<Return>", lambda _e: self.browse_path())

        ttk.Button(top, text="Browse", command=self.browse_path).pack(side="left")
        ttk.Button(top, text="Search", command=self.search).pack(
            side="left", padx=(6, 0)
        )

        # Quick-location buttons (rebuilt whenever the active tab changes).
        self.quick_frame = ttk.Frame(self)
        self.quick_frame.pack(fill="x", padx=10)

        # Bottom controls are packed first with side="bottom" so they are always
        # reserved and never clipped by the expanding panes above them.
        actions = ttk.Frame(self)
        actions.pack(side="bottom", fill="x", **pad)
        self.flash_button = ttk.Button(
            actions, text="flash", command=self.flash, state="disabled"
        )
        self.flash_button.pack(side="right")

        # Output console
        out_frame = ttk.LabelFrame(self, text="Output")
        out_frame.pack(side="bottom", fill="x", **pad)
        self.output = tk.Text(out_frame, height=6, wrap="word")
        self.output.pack(fill="both", expand=True, padx=6, pady=6)
        self.output.configure(state="disabled")

        # Browser tabs: one tree per mode (WSL / Windows).
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, **pad)
        for mode in (MODE_WSL, MODE_WINDOWS):
            self._trees[mode] = self._build_browser_tab(mode)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        # Results (scrollable radio button list)
        results_frame = ttk.LabelFrame(self, text=".hex files")
        results_frame.pack(fill="both", expand=True, **pad)

        canvas = tk.Canvas(results_frame, highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            results_frame, orient="vertical", command=canvas.yview
        )
        self.radio_container = ttk.Frame(canvas)

        self.radio_container.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.create_window((0, 0), window=self.radio_container, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        env = "Windows" if wsl_utils.is_windows() else (
            "WSL" if wsl_utils.is_wsl() else "Linux"
        )
        self._log(f"Environment detected: {env}")
        self._rebuild_quick_buttons()

    def _build_browser_tab(self, mode: str) -> ttk.Treeview:
        """Create a file-browser tab for *mode* and return its tree widget."""
        frame = ttk.Frame(self.notebook)
        self.notebook.add(frame, text=mode)

        tree = ttk.Treeview(frame, show="tree", selectmode="browse")
        tree_scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=tree_scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        tree_scroll.pack(side="right", fill="y")

        tree.bind("<<TreeviewOpen>>", self._on_tree_open)
        tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        tree.bind("<Double-1>", self._on_tree_double)
        return tree

    # ----- Mode helpers ----------------------------------------------------
    def _active_mode(self) -> str:
        """Return the mode of the currently selected browser tab."""
        try:
            return self.notebook.tab(self.notebook.select(), "text")
        except tk.TclError:
            return MODE_WSL

    def _active_tree(self) -> ttk.Treeview:
        return self._trees[self._active_mode()]

    def _on_tab_changed(self, _event: object) -> None:
        mode = self._active_mode()
        self.path_label.configure(text=f"{mode} path:")
        self._rebuild_quick_buttons()

    def _rebuild_quick_buttons(self) -> None:
        """Recreate the quick-location buttons for the active mode."""
        for child in self.quick_frame.winfo_children():
            child.destroy()
        ttk.Label(self.quick_frame, text="Go to:").pack(side="left", padx=(0, 4))
        for location in QUICK_LOCATIONS.get(self._active_mode(), []):
            ttk.Button(
                self.quick_frame,
                text=location,
                width=max(3, len(location) + 1),
                command=lambda loc=location: self._goto(loc),
            ).pack(side="left", padx=2)

    def _goto(self, location: str) -> None:
        """Resolve a quick-location, put it in the entry box, and browse it."""
        if location == "~":
            if self._active_mode() == MODE_WSL:
                try:
                    location = wsl_utils.home_dir()
                except Exception as exc:  # noqa: BLE001 - surface to the user
                    messagebox.showerror("Go to failed", str(exc))
                    return
            else:
                location = os.path.expanduser("~")
        self.path_entry.delete(0, "end")
        self.path_entry.insert(0, location)
        self.browse_path()

    # ----- Filesystem dispatch (mode-aware) --------------------------------
    def _list_dir(self, path: str) -> tuple[list[str], list[str]]:
        if self._active_mode() == MODE_WSL:
            return wsl_utils.list_dir(path)
        return _local_list_dir(path)

    def _list_hex(self, path: str) -> list[str]:
        if self._active_mode() == MODE_WSL:
            return wsl_utils.list_hex_files(path)
        return _local_list_hex(path)

    def _join(self, parent: str, name: str) -> str:
        if self._active_mode() == MODE_WSL:
            return wsl_utils.join_path(parent, name)
        return str(Path(parent) / name)

    def _to_windows_path(self, path: str) -> str:
        # Windows-mode paths are already Windows paths; WSL paths need mapping.
        if self._active_mode() == MODE_WSL:
            return wsl_utils.to_windows_path(path)
        return path

    def _parent_path(self, path: str) -> str | None:
        """Return the parent directory of *path*, or None if it is the root."""
        path = path.strip()
        if not path:
            return None
        if self._active_mode() == MODE_WSL:
            if path == "/":
                return None
            parent = path.rstrip("/").rsplit("/", 1)[0]
            return parent or "/"
        # Windows mode.
        p = Path(path)
        parent = p.parent
        if parent == p:  # already a drive root like C:\
            return None
        return str(parent)

    # ----- Tree browser ----------------------------------------------------
    def browse_path(self) -> None:
        """(Re)load the active tree rooted at the path in the entry box."""
        tree = self._active_tree()
        root_path = self.path_entry.get().strip()
        if not root_path:
            root_path = "/" if self._active_mode() == MODE_WSL else "C:\\"
        # Clear selection/focus first so deleting items cannot fire a
        # <<TreeviewSelect>> on a stale (about-to-be-deleted) item.
        tree.selection_remove(tree.selection())
        tree.focus("")
        tree.delete(*tree.get_children())

        # A ".." entry at the very top to step up one level (when not at root).
        parent = self._parent_path(root_path)
        if parent is not None:
            tree.insert(
                "",
                "end",
                text=f".. ({parent})",
                values=(parent,),
                tags=("updir",),
            )

        iid = tree.insert(
            "", "end", text=root_path, values=(root_path,), tags=("dir",)
        )
        try:
            self._load_children(tree, iid)
            tree.item(iid, open=True)
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            messagebox.showerror("Browse failed", str(exc))
            self._log(f"Browse failed: {exc}")

    def _reroot(self, path: str) -> None:
        """Make *path* the new top-level folder of the active tree."""
        self.path_entry.delete(0, "end")
        self.path_entry.insert(0, path)
        self.browse_path()

    def _node_path(self, tree: ttk.Treeview, iid: str) -> str:
        values = tree.item(iid, "values")
        return values[0] if values else ""

    def _load_children(self, tree: ttk.Treeview, iid: str) -> None:
        """Populate the children of a tree node, once."""
        if "loaded" in tree.item(iid, "tags"):
            return
        path = self._node_path(tree, iid)
        dirs, files = self._list_dir(path)

        for name in dirs:
            child_path = self._join(path, name)
            child = tree.insert(
                iid, "end", text=name + "/", values=(child_path,), tags=("dir",)
            )
            # Placeholder so the expand arrow appears; replaced on open.
            tree.insert(child, "end", text="…", values=("",))

        for name in files:
            child_path = self._join(path, name)
            tree.insert(iid, "end", text=name, values=(child_path,))

        # Preserve any existing tags (e.g. "dir") and mark as loaded.
        existing = tuple(t for t in tree.item(iid, "tags") if t != "loaded")
        tree.item(iid, tags=existing + ("loaded",))


    def _on_tree_open(self, event: object) -> None:
        tree = event.widget  # type: ignore[attr-defined]
        iid = tree.focus()
        if not iid or "loaded" in tree.item(iid, "tags"):
            return
        # Remove the placeholder, then lazily load real children.
        for child in tree.get_children(iid):
            tree.delete(child)
        try:
            self._load_children(tree, iid)
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            self._log(f"Failed to open {self._node_path(tree, iid)}: {exc}")

    def _on_tree_select(self, event: object) -> None:
        tree = event.widget  # type: ignore[attr-defined]
        iid = tree.focus()
        path = self._node_path(tree, iid)
        if not path:
            return
        # Mirror the selected node's path into the entry box.
        self.path_entry.delete(0, "end")
        self.path_entry.insert(0, path)
        # If it's a .hex file, make it directly flashable.
        if path.lower().endswith(".hex"):
            self._selected.set(path)
            self.flash_button.configure(state="normal")

    def _on_tree_double(self, event: object) -> str:
        tree = event.widget  # type: ignore[attr-defined]
        iid = tree.focus()
        tags = tree.item(iid, "tags")
        path = self._node_path(tree, iid)
        # Always return "break" so Tk's built-in double-click handler does not
        # also run its expand/collapse on items we may have just rebuilt during
        # a reroot, which would corrupt the tree state.
        if not path:
            return "break"
        # ".." or a folder: re-root the tree at that path.
        if "updir" in tags or "dir" in tags:
            self._reroot(path)
            return "break"
        # A .hex file: flash it.
        if path.lower().endswith(".hex"):
            self.flash()
        return "break"

    # ----- Actions ---------------------------------------------------------
    def search(self) -> None:
        path = self.path_entry.get().strip()
        for child in self.radio_container.winfo_children():
            child.destroy()
        self._selected.set("")
        self.flash_button.configure(state="disabled")

        if not path:
            messagebox.showwarning("nrfutil program Helper", "Enter a path first.")
            return

        try:
            files = self._list_hex(path)
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            messagebox.showerror("Search failed", str(exc))
            self._log(f"Search failed: {exc}")
            return

        if not files:
            self._log(f"No .hex files found under {path}")
            return

        for hex_path in files:
            ttk.Radiobutton(
                self.radio_container,
                text=hex_path,
                value=hex_path,
                variable=self._selected,
                command=self._on_select,
            ).pack(anchor="w", padx=6, pady=2)

        self._log(f"Found {len(files)} .hex file(s) under {path}")

    def _on_select(self) -> None:
        self.flash_button.configure(
            state="normal" if self._selected.get() else "disabled"
        )

    def flash(self) -> None:
        selected = self._selected.get()
        if not selected:
            return

        # nrfutil runs on the Windows host, so it needs the Windows path.
        try:
            firmware_win_path = self._to_windows_path(selected)
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            messagebox.showerror("Flash failed", str(exc))
            self._log(f"Path conversion failed: {exc}")
            return

        # Discover connected devices (installs the `device` command if needed).
        try:
            devices = nrf_flasher.list_devices()
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            messagebox.showerror("Flash failed", str(exc))
            self._log(f"Device discovery failed: {exc}")
            return

        serial_number: str | None = None
        if len(devices) == 0:
            messagebox.showwarning(
                "nrfutil program Helper", "No nRF devices were found. Connect one first."
            )
            self._log("No devices found.")
            return
        elif len(devices) == 1:
            serial_number = devices[0].serial_number
            self._log(f"Using device {devices[0].describe()}")
        else:
            chosen = self._choose_device(devices)
            if chosen is None:
                self._log("Flash cancelled (no device selected).")
                return
            serial_number = chosen.serial_number
            self._log(f"Selected device {chosen.describe()}")

        try:
            command_line = nrf_flasher.flash_in_terminal(
                firmware_win_path, serial_number
            )
        except Exception as exc:  # noqa: BLE001 - surface any error to the user
            messagebox.showerror("Flash failed", str(exc))
            self._log(f"Flash failed: {exc}")
            return
        self._log(f"Launched: {command_line}")

    def _choose_device(self, devices: list[Device]) -> Device | None:
        """Modal dialog listing every device; returns the chosen one or None."""
        win = tk.Toplevel(self)
        win.title("Select device to flash")
        win.transient(self)
        win.grab_set()
        win.geometry("760x320")

        ttk.Label(
            win,
            text="Multiple devices found. Select the one to flash:",
        ).pack(anchor="w", padx=10, pady=(10, 4))

        columns = ("serial", "product", "board", "ports", "traits")
        headings = {
            "serial": "Serial number",
            "product": "Product",
            "board": "Board version",
            "ports": "Ports",
            "traits": "Traits",
        }
        widths = {
            "serial": 110,
            "product": 90,
            "board": 100,
            "ports": 200,
            "traits": 220,
        }

        tree = ttk.Treeview(
            win, columns=columns, show="headings", selectmode="browse"
        )
        for col in columns:
            tree.heading(col, text=headings[col])
            tree.column(col, width=widths[col], anchor="w")

        by_iid: dict[str, Device] = {}
        for dev in devices:
            iid = tree.insert(
                "",
                "end",
                values=(
                    dev.serial_number,
                    dev.product,
                    dev.board_version,
                    "; ".join(dev.ports),
                    ", ".join(dev.traits),
                ),
            )
            by_iid[iid] = dev

        tree.pack(fill="both", expand=True, padx=10, pady=6)
        if devices:
            first = tree.get_children()[0]
            tree.selection_set(first)
            tree.focus(first)

        result: dict[str, Device | None] = {"device": None}

        def confirm() -> None:
            selection = tree.selection()
            if selection:
                result["device"] = by_iid[selection[0]]
            win.destroy()

        def cancel() -> None:
            result["device"] = None
            win.destroy()

        buttons = ttk.Frame(win)
        buttons.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(buttons, text="Flash selected", command=confirm).pack(
            side="right"
        )
        ttk.Button(buttons, text="Cancel", command=cancel).pack(
            side="right", padx=(0, 6)
        )
        tree.bind("<Double-1>", lambda _e: confirm())

        win.wait_window()
        return result["device"]

    # ----- Helpers ---------------------------------------------------------
    def _log(self, message: str) -> None:
        self.output.configure(state="normal")
        self.output.insert("end", message + "\n")
        self.output.see("end")
        self.output.configure(state="disabled")


def _local_list_dir(path: str) -> tuple[list[str], list[str]]:
    """List immediate children of a local (Windows) directory.

    Returns ``(dirs, files)`` as two sorted lists of child names.
    """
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
    return sorted(dirs), sorted(files)


def _local_list_hex(path: str) -> list[str]:
    """Recursively list ``*.hex`` files under a local (Windows) directory."""
    base = Path(path)
    if not base.exists():
        raise RuntimeError(f"Path does not exist: {path}")
    return sorted(str(p) for p in base.rglob("*.hex") if p.is_file())


def main() -> None:
    FlashApp().mainloop()


if __name__ == "__main__":
    main()
