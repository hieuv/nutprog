# `filebrowser.py` — reusable Tkinter file browser

A **self-contained, stdlib-only** Tkinter widget that gives you a lazy-loading
directory tree with full navigation chrome. It was extracted from the nrfutil
flashing app so it can be dropped into any Tkinter project unchanged.

> **For future agents:** this is a standalone module. It depends **only** on the
> Python standard library (`tkinter`, `pathlib`, `os`, `abc`). It knows nothing
> about nrfutil, WSL, or any host app. Do not add app-specific logic here —
> extend it through the `FileSystemBackend` abstraction and the callbacks
> instead. To reuse it elsewhere, copy the single file `filebrowser.py`.

## Features

- Editable address/path bar with a **Browse** button
- **Back / Forward** navigation history (per-instance)
- Clickable **breadcrumb** bar (stays visible while the tree scrolls)
- Static **quick-location** buttons + dynamic **shortcuts** (e.g. recent history)
- **Keyboard browsing**: Up/Down, Left/Right (collapse/expand), Enter (activate),
  Backspace (up a level), Alt+Left / Alt+Right (back/forward)
- **Type-ahead** jump with a reset timeout and same-letter cycling
- Optional full-width **action button** (e.g. "Search this folder")
- **Filesystem-agnostic**: browse the local disk, a remote host (SSH), WSL via
  `wsl.exe`, the contents of an archive — anything you can list.

## Quick start

```python
import tkinter as tk
from filebrowser import FileBrowser, LocalFileSystem

root = tk.Tk()
browser = FileBrowser(
    root,
    LocalFileSystem(),                 # host-OS backend (pathlib)
    path_label="Path:",
    quick_locations=["~"],             # "~" resolves to backend.home()
    action_text="Use this folder",
    on_action=lambda path: print("action:", path),
    on_activate=lambda path: print("opened file:", path),
    on_select=lambda path, is_dir: print("selected:", path, is_dir),
)
browser.pack(fill="both", expand=True)
root.mainloop()
```

The browser auto-displays `initial_path or backend.default_root` at construction,
so you usually don't need to call `browse()` yourself.

## Public API

### `class FileBrowser(ttk.Frame)`

```python
FileBrowser(
    master,
    backend,                       # a FileSystemBackend
    *,
    path_label="Path:",
    quick_locations=(),            # list of paths; "~" -> backend.home()
    initial_path=None,             # defaults to backend.default_root
    action_text=None,              # bottom button label (needs on_action)
    on_action=None,                # called with current address text
    on_activate=None,              # called with a file path (dirs handled internally)
    on_select=None,                # called with (path, is_dir) on selection
    typeahead_timeout_ms=800,
)
```

Methods:

| Method | Purpose |
| --- | --- |
| `current_address() -> str` | Text currently in the address bar. |
| `current_root() -> str \| None` | The folder the tree is rooted at. |
| `selected_path() -> str \| None` | Path of the selected node, if any. |
| `set_shortcuts(list[Shortcut])` | Replace the dynamic shortcut buttons. |
| `focus_tree()` | Give the tree keyboard focus. |
| `browse(path=None, *, record_history=True)` | (Re)root the tree at `path`. |
| `go_back()` / `go_forward()` | Navigate the back/forward history. |

### Callbacks

- `on_action(address_text: str)` — fired by the bottom action button. Receives
  the **raw address-bar text** (the host app decides what "action" means, e.g.
  "search this folder for `.hex` files").
- `on_activate(file_path: str)` — fired when a **file** is double-clicked or
  Enter is pressed on it. **Directory** activation is handled internally
  (the tree re-roots into the folder), so you only ever receive files here.
- `on_select(path: str, is_dir: bool)` — fired on every selection change.

### `class Shortcut`

```python
Shortcut(label: str, path: str, tooltip: str | None = None)
```

A dynamic quick-jump button. Pass a list of these to `set_shortcuts()` (the
host app typically builds them from recent-search history). Use the helper
`shorten_path(path, max_len=24)` to produce compact `…/parent/leaf` labels and
keep the full path as the tooltip.

## Implementing a custom backend

The widget never touches a real filesystem directly — it calls a
`FileSystemBackend`. Subclass it and implement five methods:

```python
class FileSystemBackend(ABC):
    default_root: str = "/"                       # class attribute

    def list_dir(self, path) -> tuple[list[str], list[str]]: ...  # (dirs, files)
    def join(self, parent, name) -> str: ...                      # path join
    def parent(self, path) -> str | None: ...                     # None at root
    def home(self) -> str: ...                                    # for "~"
    def breadcrumb_segments(self, path) -> list[tuple[str, str]]: # (label, full)
```

- `list_dir` returns two lists of **child names** (not full paths): directories
  and files. Sort them however you want them displayed.
- `join` builds a child path from a parent path and a child name.
- `parent` returns the parent path, or `None` when `path` is the root.
- `home` returns the path used when the user clicks a `~` quick-location.
- `breadcrumb_segments` splits a path into `(label, full_path)` ancestor pairs,
  left-to-right (root first), for the breadcrumb bar.

A ready-made `LocalFileSystem(FileSystemBackend)` (host OS, via `pathlib`) ships
with the module. Construct it with `LocalFileSystem(default_root="C:\\")` to pin
a starting drive/folder.

### Worked example: a WSL backend

The nrfutil app implements a backend that browses a WSL distro through
`wsl.exe`. It's a good template for any remote/virtual filesystem — see
`WslFileSystem` in [app.py](app.py):

```python
class WslFileSystem(FileSystemBackend):
    default_root = "/"

    def list_dir(self, path):
        return wsl_utils.list_dir(path)            # -> (dirs, files)

    def join(self, parent, name):
        return wsl_utils.join_path(parent, name)

    def parent(self, path):
        path = path.strip()
        if not path or path == "/":
            return None
        parent = path.rstrip("/").rsplit("/", 1)[0]
        return parent or "/"

    def home(self):
        return wsl_utils.home_dir()

    def breadcrumb_segments(self, path):
        segments = [("/", "/")]
        acc = ""
        for name in path.strip("/").split("/"):
            if not name:
                continue
            acc = acc + "/" + name
            segments.append((name, acc))
        return segments
```

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| Up / Down | Move selection |
| Right / Left | Expand / collapse folder |
| Enter | Activate (open folder, or fire `on_activate` for a file) |
| Backspace | Go up to the parent folder |
| Alt+Left / Alt+Right | Back / Forward |
| (type letters) | Type-ahead jump; repeat a letter to cycle matches |

## Notes for maintainers

- Keep this module **dependency-free** (stdlib only) and **app-agnostic**.
- `event_generate` cannot inject `char=`; when unit-testing the key handlers,
  build a fake event object (e.g. `type("E", (), {"widget": tree, "char": "a"})()`).
- The tree lazy-loads children on expand, so very large folders stay responsive.
