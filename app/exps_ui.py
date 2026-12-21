"""Material 3 style widgets, palettes and the KV layout (core Kivy only)."""

from __future__ import annotations

from kivy.animation import Animation
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as hexc

LIGHT = dict(
    bg="#FFFBFF", card="#F6EEF8", primary="#7D00B2", on_primary="#FFFFFF",
    primary_c="#F7D8FF", on_primary_c="#32004A", sec_c="#EBDDF0",
    on_surf="#1E1A20", on_surf_v="#4C444F", outline="#7E747F", outline_v="#CFC3D0",
    error="#BA1A1A",
)
DARK = dict(
    bg="#151218", card="#211E24", primary="#EBB2FF", on_primary="#52007A",
    primary_c="#75009F", on_primary_c="#F7D8FF", sec_c="#4D4256",
    on_surf="#E8E0E8", on_surf_v="#CFC3D0", outline="#988E99", outline_v="#4C444F",
    error="#FFB4AB",
)


def get_palette(dark: bool, system: dict | None = None) -> dict:
    """RGBA lists for every colour; ``system`` (Material You) overrides the defaults."""
    palette = {k: hexc(v) for k, v in (DARK if dark else LIGHT).items()}
    if system:
        palette.update({k: v for k, v in system.items() if k in palette})
    return palette


class M3Button(ButtonBehavior, Label):
    kind = StringProperty("filled")  # filled | tonal | outlined


class Chip(ButtonBehavior, Label):
    selected = BooleanProperty(False)


class M3Field(TextInput):
    pass


class M3Progress(Widget):
    value = NumericProperty(0)


class M3Switch(ButtonBehavior, Widget):
    active = BooleanProperty(False)
    thumb = NumericProperty(0)  # 0..1; not "t": Animation(t=...) means the transition function

    def on_active(self, _instance, value):
        Animation(thumb=1 if value else 0, duration=0.15).start(self)

    def on_release(self):
        self.active = not self.active


class SwitchRow(BoxLayout):
    text = StringProperty("")
    active = BooleanProperty(False)
    enabled = BooleanProperty(True)


KV = """
<Caption@Label>:
    size_hint_y: None
    height: dp(22)
    font_size: '13sp'
    bold: True
    color: app.c_primary
    halign: 'left'
    valign: 'middle'
    text_size: self.size

<Body@Label>:
    size_hint_y: None
    height: max(dp(24), self.texture_size[1])
    font_size: '15sp'
    color: app.c_on_surf
    halign: 'left'
    valign: 'middle'
    text_size: self.width, None

<Card@BoxLayout>:
    orientation: 'vertical'
    size_hint_y: None
    height: self.minimum_height
    padding: dp(16)
    spacing: dp(12)
    canvas.before:
        Color:
            rgba: app.c_card
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(24)]

<M3Button>:
    size_hint_y: None
    height: dp(48)
    font_size: '15sp'
    bold: True
    color: app.c_on_primary if self.kind == 'filled' else (app.c_on_primary_c if self.kind == 'tonal' else app.c_primary)
    disabled_color: app.c_outline
    canvas.before:
        Color:
            rgba: (app.c_outline_v if self.disabled else (app.c_primary if self.kind == 'filled' else (app.c_primary_c if self.kind == 'tonal' else (0, 0, 0, 0))))
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [self.height / 2]
        Color:
            rgba: app.c_outline if self.kind == 'outlined' else (0, 0, 0, 0)
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, self.height / 2)
            width: dp(1)
        Color:
            rgba: (0, 0, 0, 0.14) if self.state == 'down' else (0, 0, 0, 0)
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [self.height / 2]

<Chip>:
    size_hint: None, 1
    width: self.texture_size[0] + dp(28)
    font_size: '14sp'
    color: app.c_on_primary_c if self.selected else app.c_on_surf_v
    canvas.before:
        Color:
            rgba: app.c_sec_c if self.selected else (0, 0, 0, 0)
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(10)]
        Color:
            rgba: (0, 0, 0, 0) if self.selected else app.c_outline
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(10))
            width: dp(1)

<M3Field>:
    multiline: False
    size_hint_y: None
    height: dp(52)
    font_size: '16sp'
    padding: [dp(16), (self.height - self.line_height) / 2, dp(16), 0]
    background_normal: ''
    background_active: ''
    background_disabled_normal: ''
    background_color: (0, 0, 0, 0)
    foreground_color: app.c_on_surf
    hint_text_color: app.c_on_surf_v
    cursor_color: app.c_primary
    canvas.before:
        Color:
            rgba: app.c_primary if self.focus else app.c_outline
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(12))
            width: dp(2) if self.focus else dp(1)

<M3Progress>:
    size_hint_y: None
    height: dp(6)
    canvas:
        Color:
            rgba: app.c_outline_v
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(3)]
        Color:
            rgba: app.c_primary
        RoundedRectangle:
            pos: self.pos
            size: (max(dp(6), self.width * max(0, min(1, self.value))), self.height)
            radius: [dp(3)]

<M3Switch>:
    size_hint: None, None
    size: dp(52), dp(32)
    canvas:
        Color:
            rgba: app.c_primary if self.active else app.c_outline_v
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(16)]
        Color:
            rgba: (0, 0, 0, 0) if self.active else app.c_outline
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(16))
            width: dp(2)
        Color:
            rgba: app.c_on_primary if self.active else app.c_outline
        Ellipse:
            pos: (self.x + dp(16) + self.thumb * dp(20) - (dp(16) + dp(8) * self.thumb) / 2, self.center_y - (dp(16) + dp(8) * self.thumb) / 2)
            size: (dp(16) + dp(8) * self.thumb, dp(16) + dp(8) * self.thumb)

<SwitchRow>:
    size_hint_y: None
    height: dp(52)
    spacing: dp(12)
    opacity: 1 if self.enabled else 0.4
    Label:
        text: root.text
        font_size: '15sp'
        color: app.c_on_surf
        halign: 'left'
        valign: 'middle'
        text_size: self.size
    M3Switch:
        pos_hint: {'center_y': 0.5}
        active: root.active
        disabled: not root.enabled
        on_active: root.active = self.active

<Root>:
    orientation: 'vertical'
    canvas.before:
        Color:
            rgba: app.c_bg
        Rectangle:
            pos: self.pos
            size: self.size
    Label:
        text: 'EXPS Converter'
        size_hint_y: None
        height: dp(72)
        font_size: '26sp'
        color: app.c_on_surf
        halign: 'left'
        valign: 'middle'
        text_size: self.size
        padding: [dp(24), 0]
    ScrollView:
        do_scroll_x: False
        BoxLayout:
            orientation: 'vertical'
            size_hint_y: None
            height: self.minimum_height
            padding: [dp(16), dp(8), dp(16), dp(24)]
            spacing: dp(16)
            Card:
                Caption:
                    text: 'SAVE'
                Body:
                    text: root.save_label
                ScrollView:
                    id: chips_scroll
                    size_hint_y: None
                    height: dp(40) if root.slots else 0
                    opacity: 1 if root.slots else 0
                    do_scroll_y: False
                    BoxLayout:
                        id: chips
                        size_hint_x: None
                        width: self.minimum_width
                        spacing: dp(8)
                BoxLayout:
                    size_hint_y: None
                    height: dp(48)
                    spacing: dp(8)
                    M3Button:
                        text: 'Select files' if app.android else 'Browse'
                        on_release: root.pick_files()
                    M3Button:
                        id: folder_btn
                        text: 'Select folder'
                        kind: 'tonal'
                        on_release: root.pick_folder()
                M3Button:
                    id: scan_btn
                    text: 'Scan storage for saves'
                    kind: 'outlined'
                    on_release: root.scan_storage()
            Card:
                Caption:
                    text: 'WORLD'
                M3Field:
                    hint_text: 'World name'
                    text: root.world_name
                    on_text: root.world_name = self.text
                Caption:
                    id: out_caption
                    text: 'OUTPUT FOLDER'
                BoxLayout:
                    id: out_row
                    size_hint_y: None
                    height: dp(52)
                    spacing: dp(8)
                    M3Field:
                        text: root.out_dir
                        on_text: root.out_dir = self.text
                    M3Button:
                        text: 'Browse'
                        kind: 'tonal'
                        size_hint_x: None
                        width: dp(100)
                        on_release: root.pick_out_dir()
            Card:
                Caption:
                    text: 'OPTIONS'
                SwitchRow:
                    text: 'Generate unvisited chunks' if root.helper_ok else 'Generate unvisited chunks (desktop only)'
                    enabled: root.helper_ok
                    active: root.fill
                    on_active: root.fill = self.active
                BoxLayout:
                    size_hint_y: None
                    height: dp(52) if root.fill else 0
                    opacity: 1 if root.fill else 0
                    disabled: not root.fill
                    spacing: dp(12)
                    Label:
                        text: 'Chunks around visited ones (0 = all)'
                        font_size: '14sp'
                        color: app.c_on_surf_v
                        halign: 'left'
                        valign: 'middle'
                        text_size: self.size
                    M3Field:
                        size_hint_x: None
                        width: dp(80)
                        input_filter: 'int'
                        text: str(root.radius)
                        on_text: root.radius = int(self.text or 0)
                SwitchRow:
                    text: 'Stability remaps (end rods, pressure plates)'
                    active: root.stability
                    on_active: root.stability = self.active
                SwitchRow:
                    text: 'Vertical shift: automatic'
                    active: root.auto_offset
                    on_active: root.auto_offset = self.active
                BoxLayout:
                    size_hint_y: None
                    height: dp(52) if not root.auto_offset else 0
                    opacity: 0 if root.auto_offset else 1
                    disabled: root.auto_offset
                    spacing: dp(12)
                    Label:
                        text: 'Shift in blocks'
                        font_size: '14sp'
                        color: app.c_on_surf_v
                        halign: 'left'
                        valign: 'middle'
                        text_size: self.size
                    M3Field:
                        size_hint_x: None
                        width: dp(80)
                        text: str(root.y_offset)
                        on_text: root.y_offset = int(self.text) if self.text.lstrip('-').isdigit() else 0
            M3Button:
                text: 'Cancel' if root.busy else 'Convert'
                kind: 'tonal' if root.busy else 'filled'
                height: dp(56)
                on_release: root.cancel() if root.busy else root.convert()
            M3Progress:
                value: root.fraction
            Body:
                text: root.status
            BoxLayout:
                id: result_row
                size_hint_y: None
                height: dp(48) if root.result_ready else 0
                opacity: 1 if root.result_ready else 0
                disabled: not root.result_ready
                spacing: dp(8)
                M3Button:
                    text: 'Save as...' if app.android else 'Open folder'
                    kind: 'tonal'
                    on_release: root.save_result()
                M3Button:
                    id: open_btn
                    text: 'Open in Minecraft'
                    disabled: not root.saved_uri_ok
                    on_release: root.open_result()
            Card:
                Caption:
                    text: 'LOG'
                Body:
                    text: root.log_text
                    font_size: '12sp'
                    font_name: app.mono_font
                    color: app.c_on_surf_v
"""
