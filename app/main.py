"""
Exploration → Bedrock converter, Kivy front-end.

All conversion logic lives in tools/export_bedrock_old.py; this file collects options, runs
export_world() in a thread and shows progress. On Android, files go through the system
picker (Storage Access Framework), so no storage permission is needed.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import threading
from pathlib import Path

# Kivy needs OpenGL 2.0; "GDI Generic" (VMs, remote desktop, CI) only offers 1.1.
# ANGLE (bundled with the Windows build) provides GLES 2.0 on top of Direct3D instead.
if sys.platform == "win32":
    os.environ.setdefault("KIVY_GL_BACKEND", "angle_sdl2")

HERE = Path(__file__).resolve().parent
for extra in (HERE.parent / "tools", HERE.parent, HERE):
    sys.path.insert(0, str(extra))

from kivy import kivy_data_dir
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.properties import (
    BooleanProperty, ColorProperty, ListProperty, NumericProperty, StringProperty,
)
from kivy.uix.boxlayout import BoxLayout
from kivy.utils import platform

import build_terraingen
import exps_ui
import export_bedrock_old as exporter

ANDROID = platform == "android"
if ANDROID:
    import exps_androidio as aio


def default_out_dir() -> str:
    return str(Path.home() / "Downloads")


def windows_dark() -> bool:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except Exception:
        return False


# --- desktop dialogs (native where possible) ------------------------------------


def _tk_dialog(kind: str, **options) -> str:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "file":
            return filedialog.askopenfilename(**options)
        return filedialog.askdirectory(**options)
    finally:
        root.destroy()


class Root(BoxLayout):
    save_path = StringProperty("")
    save_label = StringProperty("No save selected")
    slots = ListProperty([])
    world_name = StringProperty("")
    out_dir = StringProperty(default_out_dir())
    fill = BooleanProperty(False)
    radius = NumericProperty(8)
    stability = BooleanProperty(False)
    auto_offset = BooleanProperty(True)
    y_offset = NumericProperty(0)
    busy = BooleanProperty(False)
    helper_ok = BooleanProperty(False)
    fraction = NumericProperty(0)
    status = StringProperty("")
    log_text = StringProperty("")
    result_ready = BooleanProperty(False)
    saved_uri_ok = BooleanProperty(False)

    def __init__(self, **kw):
        super().__init__(**kw)
        self._cancel = threading.Event()
        self._result: Path | None = None
        self._saved_uri = None
        self.helper_ok = bool(build_terraingen.helpers(build=False))
        self._work_dir = Path(App.get_running_app().user_data_dir) / "work"
        if ANDROID:  # desktop-only widgets
            for name in ("out_caption", "out_row"):
                self.ids[name].parent.remove_widget(self.ids[name])
        else:  # Android-only widgets
            self.ids.scan_btn.parent.remove_widget(self.ids.scan_btn)
            self.ids.folder_btn.parent.remove_widget(self.ids.folder_btn)
            self.ids.open_btn.parent.remove_widget(self.ids.open_btn)

    # --- selecting a save -----------------------------------------------------
    def set_slots(self, paths: list[Path]) -> None:
        self.slots = [str(p) for p in paths]
        box = self.ids.chips
        box.clear_widgets()
        for p in self.slots:
            chip = exps_ui.Chip(text=Path(p).name, selected=(p == self.save_path))
            chip.bind(on_release=lambda _w, p=p: self.select_slot(p))
            box.add_widget(chip)

    def select_slot(self, path: str) -> None:
        self.save_path = path
        self.save_label = Path(path).name
        self.world_name = f"EXPS {Path(path).stem}"
        for chip in self.ids.chips.children:
            chip.selected = chip.text == Path(path).name

    def pick_files(self) -> None:
        if ANDROID:
            aio.pick_files(lambda uris: Clock.schedule_once(lambda _dt: self._import(uris, None)))
            return
        try:
            chosen = _tk_dialog("file", title="Select a save",
                                filetypes=[("EXPS saves", "*.dat"), ("All files", "*.*")])
        except Exception:
            self.status = "File dialog unavailable"
            return
        if chosen:
            self.set_slots([Path(chosen)])
            self.select_slot(chosen)

    def pick_folder(self) -> None:
        if ANDROID:
            aio.pick_folder(lambda tree: Clock.schedule_once(
                lambda _dt: self._import([], tree) if tree is not None else None))

    def scan_storage(self) -> None:
        """Look for saves by path. Needs 'All files access' (Android 11+) or storage permission."""
        if not aio.has_storage_access():
            self.status = "Allow file access, then tap Scan again"
            aio.request_storage_access()
            return
        self.status = "Scanning storage ..."

        def work():
            try:
                found = aio.scan_for_saves()
            except Exception as e:
                Clock.schedule_once(lambda _dt: setattr(self, "status", f"Scan failed: {e}"))
                return
            Clock.schedule_once(lambda _dt: self._scanned(found))

        aio.run_in_thread(work)

    def _scanned(self, found: list[Path]) -> None:
        if not found:
            self.status = "No saveNN.dat found (Android/data is not readable by apps)"
            return
        self.set_slots(found)
        self.select_slot(str(found[0]))
        self.status = f"Found {len(found)} save(s)"

    def pick_out_dir(self) -> None:
        try:
            chosen = _tk_dialog("dir", title="Output folder", initialdir=self.out_dir)
        except Exception:
            return
        if chosen:
            self.out_dir = chosen

    def _import(self, uris: list, tree) -> None:
        if not uris and tree is None:
            return
        self.status = "Importing ..."

        def work():
            try:
                paths = aio.import_selection(
                    uris, tree, self._work_dir / "imported",
                    lambda text: Clock.schedule_once(lambda _dt: setattr(self, "status", text)),
                )
            except Exception as e:
                Clock.schedule_once(lambda _dt: setattr(self, "status", f"Import failed: {e}"))
                return
            Clock.schedule_once(lambda _dt: self._imported(paths))

        aio.run_in_thread(work)

    def _imported(self, paths: list[Path]) -> None:
        saves = sorted(p for p in paths if p.suffix.lower() == ".dat")
        if not saves:
            self.status = "No .dat save found in the selection"
            return
        self.set_slots(saves)
        self.select_slot(str(saves[0]))
        self.status = f"Imported {len(paths)} file(s)"

    # --- conversion -----------------------------------------------------------
    def log(self, text: str) -> None:
        Clock.schedule_once(lambda _dt: setattr(self, "log_text", self.log_text + text + "\n"))

    def convert(self) -> None:
        save = Path(self.save_path.strip().strip('"')) if self.save_path else None
        if not save or not save.is_file():
            self.status = "Select a save file first"
            return
        self.busy, self.fraction, self.log_text = True, 0, ""
        self.result_ready = self.saved_uri_ok = False
        self._cancel.clear()
        out = self._work_dir / "export" if ANDROID else Path(self.out_dir.strip().strip('"'))
        if ANDROID:
            shutil.rmtree(out, ignore_errors=True)
        options = dict(
            world_name=self.world_name.strip() or None,
            stability=self.stability,
            fill_unvisited=self.fill and self.helper_ok,
            fill_radius=int(self.radius),
            y_offset=None if self.auto_offset else int(self.y_offset),
        )
        self.status = "Starting ..."
        threading.Thread(target=self._work, args=(save, out, options), daemon=True).start()

    def cancel(self) -> None:
        self._cancel.set()
        self.status = "Cancelling ..."

    def _progress(self, stage, done, total) -> None:
        def ui(_dt):
            self.status = f"{stage}: {done}" + (f" / {total}" if total else "")
            self.fraction = done / total if total else 0

        Clock.schedule_once(ui)

    def _work(self, save: Path, out: Path, options: dict) -> None:
        class Sink:
            def write(_s, text):
                if text.strip():
                    self.log(text.rstrip())

            def flush(_s):
                pass

        exporter.log = self.log
        result, message = None, ""
        try:
            out.mkdir(parents=True, exist_ok=True)
            with contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
                result = Path(exporter.export_world(
                    save, out, progress=self._progress, cancel=self._cancel.is_set, **options
                ))
            if ANDROID:  # the .mcworld is all we keep; the folder would double the storage use
                shutil.rmtree(result.with_suffix(""), ignore_errors=True)
            message = "Converted. Choose where to save it" if ANDROID else f"Done: {result}"
        except exporter.ConversionCancelled:
            message = "Cancelled"
        except Exception as e:  # shown to the user, details in the log
            import traceback

            self.log(traceback.format_exc())
            message = f"Failed: {e}"

        def finish(_dt):
            self.status, self.busy = message, False
            if result is not None:
                self._result = result
                self.fraction = 1
                self.result_ready = True
                if ANDROID:
                    self.save_result()

        Clock.schedule_once(finish)

    # --- result ---------------------------------------------------------------
    def save_result(self) -> None:
        if self._result is None:
            return
        if not ANDROID:
            try:
                os.startfile(self._result.parent)  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        aio.create_document(
            self._result.name,
            lambda uri: Clock.schedule_once(lambda _dt: self._save_to(uri)),
        )

    def _save_to(self, uri) -> None:
        if uri is None:
            self.status = "Not saved yet: tap Save as..."
            return
        self.status = "Saving ..."

        def work():
            try:
                aio.copy_to_uri(self._result, uri)
            except Exception as e:
                Clock.schedule_once(lambda _dt: setattr(self, "status", f"Saving failed: {e}"))
                return

            def ok(_dt):
                self._saved_uri = uri
                self.saved_uri_ok = True
                self.status = "Saved. Open it with Minecraft"

            Clock.schedule_once(ok)

        aio.run_in_thread(work)

    def open_result(self) -> None:
        if ANDROID and self._saved_uri is not None:
            aio.open_uri(self._saved_uri)


class ConverterApp(App):
    title = "EXPS Converter"
    android = BooleanProperty(ANDROID)
    mono_font = StringProperty("Roboto")
    c_bg = ColorProperty([1, 1, 1, 1])
    c_card = ColorProperty([1, 1, 1, 1])
    c_primary = ColorProperty([0.5, 0, 0.7, 1])
    c_on_primary = ColorProperty([1, 1, 1, 1])
    c_primary_c = ColorProperty([1, 1, 1, 1])
    c_on_primary_c = ColorProperty([0, 0, 0, 1])
    c_sec_c = ColorProperty([1, 1, 1, 1])
    c_on_surf = ColorProperty([0, 0, 0, 1])
    c_on_surf_v = ColorProperty([0, 0, 0, 1])
    c_outline = ColorProperty([0.5, 0.5, 0.5, 1])
    c_outline_v = ColorProperty([0.8, 0.8, 0.8, 1])

    def apply_palette(self) -> None:
        if ANDROID:
            dark = aio.is_dark()
            palette = exps_ui.get_palette(dark, aio.system_palette(dark))
        else:
            dark = windows_dark() if sys.platform == "win32" else False
            palette = exps_ui.get_palette(dark)
        for name, value in palette.items():
            if hasattr(self, f"c_{name}"):
                setattr(self, f"c_{name}", value)
        Window.clearcolor = palette["bg"]
        if ANDROID:
            aio.style_system_bars(palette["bg"], light_icons_off=not dark)

    def build(self):
        mono = os.path.join(kivy_data_dir, "fonts", "RobotoMono-Regular.ttf")
        if os.path.isfile(mono):
            self.mono_font = mono
        Window.softinput_mode = "below_target"
        self.apply_palette()
        Builder.load_string(exps_ui.KV)
        return Root()


if __name__ == "__main__":
    ConverterApp().run()
