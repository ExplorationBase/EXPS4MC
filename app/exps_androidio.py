"""
Android-only helpers (pyjnius): the system file picker (Storage Access Framework),
copying content:// URIs, saving the result and Material You colours.

The SAF needs no storage permission: the user hands the app exactly the files they pick.
Importing this module outside Android raises ImportError.
"""

from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path
from typing import Callable

from android import activity as android_activity  # type: ignore
from jnius import autoclass, cast  # type: ignore

PythonActivity = autoclass("org.kivy.android.PythonActivity")
Intent = autoclass("android.content.Intent")
String = autoclass("java.lang.String")

RESULT_OK = -1
REQ_FILES, REQ_TREE, REQ_SAVE = 4101, 4102, 4103
DIR_MIME = "vnd.android.document/directory"
SAVE_NAME = re.compile(r"\.(dat|dds|dat-journal)$", re.I)

_callbacks: dict[int, Callable] = {}


def _activity():
    return PythonActivity.mActivity


def _on_result(request: int, result: int, intent) -> None:
    callback = _callbacks.pop(request, None)
    if callback:
        callback(result == RESULT_OK, intent)


android_activity.bind(on_activity_result=_on_result)


# --- pickers ------------------------------------------------------------------


def pick_files(callback: Callable[[list], None]) -> None:
    """callback(uris) with the chosen documents (empty list if cancelled)."""
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType("*/*")
    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, True)

    def done(ok, data):
        uris = []
        if ok and data is not None:
            clip = data.getClipData()
            if clip is not None:
                uris = [clip.getItemAt(i).getUri() for i in range(clip.getItemCount())]
            elif data.getData() is not None:
                uris = [data.getData()]
        callback(uris)

    _callbacks[REQ_FILES] = done
    _activity().startActivityForResult(intent, REQ_FILES)


def pick_folder(callback: Callable[[object | None], None]) -> None:
    """callback(tree_uri or None)."""
    intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)

    def done(ok, data):
        callback(data.getData() if ok and data is not None else None)

    _callbacks[REQ_TREE] = done
    _activity().startActivityForResult(intent, REQ_TREE)


def create_document(name: str, callback: Callable[[object | None], None]) -> None:
    """Ask where to save ``name``; callback(uri or None)."""
    intent = Intent(Intent.ACTION_CREATE_DOCUMENT)
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    intent.setType("application/octet-stream")
    intent.putExtra(Intent.EXTRA_TITLE, name)

    def done(ok, data):
        callback(data.getData() if ok and data is not None else None)

    _callbacks[REQ_SAVE] = done
    _activity().startActivityForResult(intent, REQ_SAVE)


# --- reading and writing URIs -------------------------------------------------


def display_name(uri) -> str:
    cursor = _activity().getContentResolver().query(uri, None, None, None, None)
    name = ""
    if cursor is not None:
        try:
            index = cursor.getColumnIndex("_display_name")
            if index >= 0 and cursor.moveToFirst():
                name = cursor.getString(index) or ""
        finally:
            cursor.close()
    return name or "file"


def list_tree(tree_uri, max_depth: int = 3) -> list[tuple[str, object]]:
    """(name, document uri) of every file below a picked folder."""
    contract = autoclass("android.provider.DocumentsContract")
    resolver = _activity().getContentResolver()
    found: list[tuple[str, object]] = []

    def walk(document_id: str, depth: int) -> None:
        children = contract.buildChildDocumentsUriUsingTree(tree_uri, document_id)
        cursor = resolver.query(
            children, ["document_id", "_display_name", "mime_type"], None, None, None
        )
        if cursor is None:
            return
        try:
            while cursor.moveToNext():
                child_id, name, mime = cursor.getString(0), cursor.getString(1), cursor.getString(2)
                if mime == DIR_MIME:
                    if depth < max_depth:
                        walk(child_id, depth + 1)
                else:
                    found.append((name, contract.buildDocumentUriUsingTree(tree_uri, child_id)))
        finally:
            cursor.close()

    walk(contract.getTreeDocumentId(tree_uri), 0)
    return found


def _copy_from_uri(uri, dest: Path) -> None:
    pfd = _activity().getContentResolver().openFileDescriptor(uri, "r")
    fd = pfd.detachFd()  # we own the descriptor now; Python closes it
    with os.fdopen(fd, "rb") as src, open(dest, "wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)


def copy_to_uri(source: Path, uri) -> None:
    pfd = _activity().getContentResolver().openFileDescriptor(uri, "wt")
    fd = pfd.detachFd()
    with open(source, "rb") as src, os.fdopen(fd, "wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)


def import_selection(uris: list, tree, dest: Path, progress: Callable[[str], None]) -> list[Path]:
    """Copy the picked saves (and .dds / -journal companions) into ``dest``."""
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    if tree is not None:
        items = [(n, u) for n, u in list_tree(tree) if SAVE_NAME.search(n)]
    else:
        items = [(display_name(u), u) for u in uris]
    copied = []
    for i, (name, uri) in enumerate(items, 1):
        safe = os.path.basename(name) or f"file{i}"
        progress(f"Importing {safe} ({i}/{len(items)})")
        target = dest / safe
        _copy_from_uri(uri, target)
        copied.append(target)
    return copied


# --- optional path-based access -------------------------------------------------

SAVE_FILE = re.compile(r"^save\d*\.dat$", re.I)


def _api() -> int:
    return int(autoclass("android.os.Build$VERSION").SDK_INT)


def has_storage_access() -> bool:
    """'All files access' (Android 11+) or the legacy storage permission."""
    try:
        if _api() >= 30:
            return bool(autoclass("android.os.Environment").isExternalStorageManager())
        from android.permissions import Permission, check_permission  # type: ignore

        return bool(check_permission(Permission.READ_EXTERNAL_STORAGE))
    except Exception:
        return False


def request_storage_access() -> None:
    try:
        if _api() >= 30:
            settings = autoclass("android.provider.Settings")
            uri = autoclass("android.net.Uri").parse("package:" + _activity().getPackageName())
            intent = Intent(settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, uri)
            _activity().startActivity(intent)
        else:
            from android.permissions import Permission, request_permissions  # type: ignore

            request_permissions([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
    except Exception:
        pass


def scan_for_saves(max_depth: int = 4) -> list[Path]:
    """saveNN.dat files below shared storage (Android/ and hidden folders are skipped)."""
    root = Path("/storage/emulated/0")
    found: list[Path] = []
    base = len(root.parts)
    for folder, dirs, files in os.walk(root):
        depth = len(Path(folder).parts) - base
        dirs[:] = [d for d in dirs if not d.startswith(".") and not (depth == 0 and d == "Android")]
        if depth >= max_depth:
            dirs[:] = []
        found.extend(Path(folder) / f for f in files if SAVE_FILE.match(f))
    return sorted(found)


def run_in_thread(fn: Callable, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def open_uri(uri) -> None:
    """Hand a saved .mcworld to Minecraft (or whichever app can open it)."""
    intent = Intent(Intent.ACTION_VIEW)
    intent.setDataAndType(uri, "application/octet-stream")
    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    title = cast("java.lang.CharSequence", String("Open world with"))
    _activity().startActivity(Intent.createChooser(intent, title))


# --- Material You ---------------------------------------------------------------


def is_dark() -> bool:
    try:
        ui_mode = _activity().getResources().getConfiguration().uiMode
        return (ui_mode & 0x30) == 0x20
    except Exception:
        return False


def system_palette(dark: bool) -> dict | None:
    """Dynamic colours (Android 12+), or None."""
    try:
        res_color = autoclass("android.R$color")
        resources, theme = _activity().getResources(), _activity().getTheme()

        def c(name: str):
            value = resources.getColor(getattr(res_color, f"system_{name}"), theme) & 0xFFFFFFFF
            return [((value >> 16) & 255) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255, 1.0]

        if dark:
            return dict(
                bg=c("neutral1_900"), card=c("neutral1_800"), primary=c("accent1_200"),
                on_primary=c("accent1_800"), primary_c=c("accent1_700"), on_primary_c=c("accent1_100"),
                sec_c=c("accent2_700"), on_surf=c("neutral1_100"), on_surf_v=c("neutral2_200"),
                outline=c("neutral2_400"), outline_v=c("neutral2_700"),
            )
        return dict(
            bg=c("neutral1_10"), card=c("neutral2_50"), primary=c("accent1_600"),
            on_primary=c("accent1_0"), primary_c=c("accent1_100"), on_primary_c=c("accent1_900"),
            sec_c=c("accent2_100"), on_surf=c("neutral1_900"), on_surf_v=c("neutral2_700"),
            outline=c("neutral2_500"), outline_v=c("neutral2_200"),
        )
    except Exception:  # Android < 12: no system colours
        return None


def style_system_bars(rgba: list, light_icons_off: bool) -> None:
    """Paint status/navigation bars with the page colour (best effort)."""
    try:
        from android.runnable import run_on_ui_thread  # type: ignore

        r, g, b = (int(round(v * 255)) for v in rgba[:3])
        colour = (0xFF << 24) | (r << 16) | (g << 8) | b
        if colour > 0x7FFFFFFF:
            colour -= 1 << 32

        @run_on_ui_thread
        def apply():
            window = _activity().getWindow()
            window.clearFlags(0x04000000)  # FLAG_TRANSLUCENT_STATUS
            window.addFlags(-0x80000000)  # FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS
            window.setStatusBarColor(colour)
            window.setNavigationBarColor(colour)
            view = window.getDecorView()
            flags = view.getSystemUiVisibility()
            if light_icons_off:  # light page: dark icons
                flags |= 0x2000 | 0x10
            else:
                flags &= ~(0x2000 | 0x10)
            view.setSystemUiVisibility(flags)

        apply()
    except Exception:
        pass
