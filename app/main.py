"""
Exploration → Bedrock converter, Kivy front-end (first release).

All conversion logic lives in tools/export_bedrock_old.py; this file only collects
options, runs export_world() in a thread and shows progress.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from pathlib import Path

# Kivy needs OpenGL 2.0; "GDI Generic" (VMs, remote desktop, CI) only offers 1.1.
# ANGLE (bundled with the Windows build) provides GLES 2.0 on top of Direct3D instead.
if sys.platform == "win32":
    os.environ.setdefault("KIVY_GL_BACKEND", "angle_sdl2")

ROOT = Path(__file__).resolve().parent.parent
for extra in (ROOT / "tools", ROOT):
    sys.path.insert(0, str(extra))

from kivy.app import App
from kivy.clock import Clock
from kivy.lang import Builder
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.popup import Popup
from kivy.utils import platform

import export_bedrock_old as exporter
import build_terraingen

KV = """
<Row@BoxLayout>:
    size_hint_y: None
    height: dp(44)
    spacing: dp(6)

<Root>:
    orientation: 'vertical'
    padding: dp(10)
    spacing: dp(8)
    Label:
        text: 'Exploration to Minecraft Bedrock'
        font_size: '20sp'
        size_hint_y: None
        height: dp(36)
    Row:
        TextInput:
            id: save
            hint_text: 'Save file (saveNN.dat)'
            text: root.save_path
            on_text: root.save_path = self.text
            multiline: False
        Button:
            text: 'Browse'
            size_hint_x: None
            width: dp(90)
            on_release: root.browse()
    Row:
        TextInput:
            hint_text: 'World name'
            text: root.world_name
            on_text: root.world_name = self.text
            multiline: False
    Row:
        TextInput:
            hint_text: 'Output folder'
            text: root.out_dir
            on_text: root.out_dir = self.text
            multiline: False
    Row:
        CheckBox:
            size_hint_x: None
            width: dp(40)
            active: root.fill
            disabled: not root.helper_ok
            on_active: root.fill = self.active
        Label:
            text: 'Generate unvisited chunks' if root.helper_ok else 'Generate unvisited chunks (not available)'
            halign: 'left'
            text_size: self.size
            valign: 'middle'
        TextInput:
            size_hint_x: None
            width: dp(70)
            text: str(root.radius)
            input_filter: 'int'
            multiline: False
            disabled: not root.fill
            on_text: root.radius = int(self.text or 0)
    Row:
        CheckBox:
            size_hint_x: None
            width: dp(40)
            active: root.stability
            on_active: root.stability = self.active
        Label:
            text: 'Stability remaps (end rods, pressure plates)'
            halign: 'left'
            text_size: self.size
            valign: 'middle'
    Row:
        CheckBox:
            size_hint_x: None
            width: dp(40)
            active: root.auto_offset
            on_active: root.auto_offset = self.active
        Label:
            text: 'Vertical shift: automatic'
            halign: 'left'
            text_size: self.size
            valign: 'middle'
        TextInput:
            size_hint_x: None
            width: dp(70)
            text: str(root.y_offset)
            input_filter: 'int'
            multiline: False
            disabled: root.auto_offset
            on_text: root.y_offset = int(self.text) if self.text.lstrip('-').isdigit() else 0
    Row:
        Button:
            text: 'Cancel' if root.busy else 'Convert'
            on_release: root.cancel() if root.busy else root.convert()
    ProgressBar:
        size_hint_y: None
        height: dp(10)
        max: 1
        value: root.fraction
    Label:
        text: root.status
        size_hint_y: None
        height: dp(24)
    ScrollView:
        Label:
            id: log
            text: root.log_text
            size_hint_y: None
            height: self.texture_size[1]
            text_size: self.width, None
            font_size: '12sp'
"""


def default_out_dir() -> str:
    if platform == "android":
        try:
            from android.storage import primary_external_storage_path  # type: ignore

            return str(Path(primary_external_storage_path()) / "Download")
        except ImportError:
            pass
    return str(Path.home() / "Downloads")


class Root(BoxLayout):
    save_path = StringProperty("")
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

    def __init__(self, **kw):
        super().__init__(**kw)
        self._cancel = threading.Event()
        self.helper_ok = bool(build_terraingen.helpers(build=False))

    # --- file picking ---------------------------------------------------------
    def browse(self):
        start = Path(self.save_path).parent if self.save_path else Path(self.out_dir)
        chooser = FileChooserListView(path=str(start if start.is_dir() else Path.home()),
                                      filters=["*.dat"])
        popup = Popup(title="Select a save", content=chooser, size_hint=(0.95, 0.9))

        def picked(_chooser, selection, *_):
            if selection:
                self.save_path = selection[0]
                if not self.world_name:
                    self.world_name = Path(selection[0]).stem
                popup.dismiss()

        chooser.bind(on_submit=picked)
        popup.open()

    # --- conversion -------------------------------------------------------------
    def log(self, text: str):
        Clock.schedule_once(lambda _dt: setattr(self, "log_text", self.log_text + text + "\n"))

    def convert(self):
        save = Path(self.save_path.strip().strip('"'))
        if not save.is_file():
            self.status = "Select a save file first"
            return
        self.busy, self.fraction, self.log_text, self.status = True, 0, "", "Starting ..."
        self._cancel.clear()
        options = dict(
            world_name=self.world_name.strip() or None,
            stability=self.stability,
            fill_unvisited=self.fill and self.helper_ok,
            fill_radius=int(self.radius),
            y_offset=None if self.auto_offset else int(self.y_offset),
        )
        out = Path(self.out_dir.strip().strip('"'))
        threading.Thread(target=self._work, args=(save, out, options), daemon=True).start()

    def cancel(self):
        self._cancel.set()
        self.status = "Cancelling ..."

    def _progress(self, stage, done, total):
        def ui(_dt):
            self.status = f"{stage}: {done}" + (f" / {total}" if total else "")
            self.fraction = done / total if total else 0

        Clock.schedule_once(ui)

    def _work(self, save: Path, out: Path, options: dict):
        class Sink:
            def write(_s, text):
                if text.strip():
                    self.log(text.rstrip())

            def flush(_s):
                pass

        exporter.log = self.log
        try:
            out.mkdir(parents=True, exist_ok=True)
            with contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
                result = exporter.export_world(
                    save, out, progress=self._progress, cancel=self._cancel.is_set, **options
                )
            message = f"Done: {result.with_suffix('.mcworld')}"
        except exporter.ConversionCancelled:
            message = "Cancelled"
        except Exception as e:  # shown to the user, details in the log
            import traceback

            self.log(traceback.format_exc())
            message = f"Failed: {e}"

        def finish(_dt):
            self.status, self.busy = message, False
            self.fraction = 1 if message.startswith("Done") else self.fraction

        Clock.schedule_once(finish)


class ConverterApp(App):
    title = "EXPS → Bedrock"

    def build(self):
        if platform == "android":
            try:
                from android.permissions import Permission, request_permissions  # type: ignore

                request_permissions([Permission.READ_EXTERNAL_STORAGE, Permission.WRITE_EXTERNAL_STORAGE])
            except ImportError:
                pass
        Builder.load_string(KV)
        return Root()


if __name__ == "__main__":
    ConverterApp().run()
