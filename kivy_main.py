"""PyForge cross-platform IDE front end.

The same Kivy UI runs on Windows, Linux and Android. Desktop platforms get a
persistent PTY-backed integrated shell; Android gets the embedded Python
runner because APKs do not have a general OS shell.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import traceback
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.core.clipboard import Clipboard
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.codeinput import CodeInput
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.treeview import TreeView, TreeViewLabel
from kivy.storage.jsonstore import JsonStore

from pygments.lexers import PythonLexer

from Core.kivy_runtime import (
    ANDROID,
    ProjectError,
    create_project,
    create_standalone_script,
    default_projects_dir,
    discover_interpreters,
    interpreter_for_project,
    open_project_root,
    parse_python,
)
from Core.project_format import write_project_manifest
from Core.kivy_git import (
    GitIntegrationError,
    add_remote,
    commit_changes,
    create_branch,
    init_repository,
    list_branches,
    list_remotes,
    pull_remote,
    push_remote,
    recent_history,
    repository_status,
    stage_all,
    switch_branch,
    unstage_all,
)
from Core.python_releases import fetch_python_releases, python_release_url
from Core.kivy_terminal import (
    AndroidScriptRunner,
    PythonProcess,
    TerminalSession,
    TerminalUnavailable,
)


_BG = (0.055, 0.067, 0.085, 1)
_PANEL = (0.075, 0.09, 0.115, 1)
_PANEL_ALT = (0.095, 0.115, 0.145, 1)
_BORDER = (0.15, 0.18, 0.22, 1)
_TEXT = (0.88, 0.91, 0.95, 1)
_MUTED = (0.55, 0.61, 0.69, 1)
_ACCENT = (0.28, 0.55, 0.88, 1)
_GREEN = (0.28, 0.65, 0.47, 1)
_RED = (0.78, 0.31, 0.33, 1)
_TEXT_EXTENSIONS = {
    ".py", ".pyw", ".txt", ".md", ".rst", ".json", ".toml", ".yaml",
    ".yml", ".xml", ".csv", ".tsv", ".ini", ".cfg", ".conf", ".html",
    ".htm", ".css", ".js", ".ts", ".sql", ".sh", ".bat", ".ps1",
    ".gitignore", ".env.example",
}
_ANSI_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")


def _button(text, callback=None, width=None, color=None):
    button = Button(
        text=text, size_hint=(None if width else 1, None),
        width=dp(width) if width else 1, height=dp(38),
        background_normal="", background_down="",
        background_color=color or _PANEL_ALT,
        color=_TEXT, font_size="13sp",
        padding=(dp(10), dp(5)),
    )
    if callback:
        button.bind(on_release=callback)
    return button


def _label(text, size=13, color=None, bold=False, **kwargs):
    if "width" in kwargs:
        kwargs.setdefault("size_hint_x", None)
    widget = Label(
        text=str(text), size_hint_y=None, height=dp(kwargs.pop("height", 26)),
        font_size=f"{size}sp", color=color or _TEXT,
        bold=bold, halign=kwargs.pop("halign", "left"),
        valign=kwargs.pop("valign", "middle"), **kwargs,
    )
    widget.bind(size=lambda obj, value: setattr(obj, "text_size", value))
    return widget


def _text_input(text="", hint="", multiline=False, readonly=False):
    field = TextInput(
        text=text, hint_text=hint, multiline=multiline, readonly=readonly,
        size_hint_y=None, height=dp(40), font_size="14sp",
        background_normal="", background_active="", background_color=_PANEL_ALT,
        foreground_color=_TEXT, hint_text_color=_MUTED,
        cursor_color=(0.45, 0.7, 1, 1), padding=(dp(10), dp(9)),
    )
    return field


class TerminalCommandInput(TextInput):
    """Focus sink that forwards keyboard input to the active terminal session."""

    def __init__(self, app, **kwargs):
        self.app = app
        super().__init__(**kwargs)

    def keyboard_on_key_down(self, window, keycode, text, modifiers):
        # Printable text arrives through keyboard_on_textinput. This handler
        # only forwards terminal control keys, never editing them into a
        # separate command-line buffer.
        if self.app._terminal_key_down(self, keycode, text, modifiers):
            return True
        # Desktop providers may deliver text with key-down; managed IMEs use
        # keyboard_on_textinput below. Avoid dropping printable characters on
        # platforms that do not send a separate text-input event.
        blocked = {"ctrl", "alt", "meta"} & set(modifiers)
        if text and not blocked and not getattr(Window, "managed_textinput", False):
            self.app._terminal_text_input(text)
        return True

    def keyboard_on_textinput(self, window, text):
        self.app._terminal_text_input(text)
        return True


class ProjectTreeNode(TreeViewLabel):
    def __init__(self, app, path, **kwargs):
        self.app = app
        self.path = Path(path)
        super().__init__(**kwargs)

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and touch.is_double_tap:
            if self.path.is_file():
                self.app.open_path(self.path)
        return super().on_touch_down(touch)


class PyForgeApp(App):
    title = "PyForge"

    def __init__(self, launch_target=None, **kwargs):
        super().__init__(**kwargs)
        self.launch_target = Path(launch_target).expanduser() if launch_target else None
        self.current_project = None
        self.project_manifest = None
        self.project_metadata = {}
        self.selected_interpreter = None
        self.settings_store = None
        self._interpreter_scan_thread = None
        self.open_tabs = []
        self.active_tab = None
        self.run_session = None
        self.android_runner = None
        self.terminal_sessions = []
        self.active_terminal = None
        self._panel_name = "console"
        self._narrow_layout = False
        self._sidebar_visible = True
        self._creating_project = False
        self._status_event = None
        self._project_build_thread = None
        self._git_thread = None
        self._python_catalog_thread = None

    @property
    def is_android(self):
        return ANDROID

    def build(self):
        Window.clearcolor = _BG
        try:
            default_projects_dir(self.user_data_dir).mkdir(parents=True, exist_ok=True)
            self.settings_store = JsonStore(
                str(Path(self.user_data_dir) / "settings.json")
            )
            if self.settings_store.exists("python"):
                self.selected_interpreter = self.settings_store.get("python").get("path")
        except OSError as exc:
            # Keep the application launchable; the user can select another path.
            import logging
            logging.warning("Could not prepare default projects folder: %s", exc)
        if not ANDROID:
            Window.minimum_width = dp(620)
            Window.minimum_height = dp(420)
        self._build_shell()
        self._show_welcome()
        Window.bind(size=self._on_window_size, on_keyboard=self._on_keyboard)
        if self.launch_target:
            Clock.schedule_once(lambda _dt: self._open_launch_target(), 0.15)
        return self.root

    # ------------------------------------------------------------------
    # Main layout
    # ------------------------------------------------------------------
    def _build_shell(self):
        self.root = BoxLayout(orientation="vertical", spacing=dp(1), padding=dp(1))
        self.root.add_widget(self._build_toolbar())

        self.workspace = BoxLayout(orientation="horizontal", spacing=dp(1))
        self.root.add_widget(self.workspace)

        self.sidebar = self._build_sidebar()
        self.workspace.add_widget(self.sidebar)

        self.main_area = BoxLayout(orientation="vertical", spacing=dp(1))
        self.workspace.add_widget(self.main_area)

        self.tabs_scroll = ScrollView(
            size_hint_y=None, height=dp(38), do_scroll_y=False,
            bar_width=dp(3), scroll_type=["bars", "content"],
        )
        self.tabs_bar = BoxLayout(
            orientation="horizontal", size_hint=(None, 1), width=dp(10),
            spacing=dp(2), padding=(dp(4), dp(2)),
        )
        self.tabs_bar.bind(minimum_width=self.tabs_bar.setter("width"))
        self.tabs_scroll.add_widget(self.tabs_bar)
        self.main_area.add_widget(self.tabs_scroll)

        self.editor_host = BoxLayout(orientation="vertical")
        self.main_area.add_widget(self.editor_host)

        self.bottom_panel = self._build_bottom_panel()
        self.main_area.add_widget(self.bottom_panel)

        self.status_bar = BoxLayout(
            orientation="horizontal", size_hint_y=None,
            height=dp(25), padding=(dp(8), 0), spacing=dp(12),
        )
        self.status_text = _label("Ready", 11, _MUTED, height=25)
        self.cursor_text = _label("Ln 1, Col 1", 11, _MUTED, height=25)
        self.platform_text = _label(
            "Android runtime" if self.is_android else ("Windows" if os.name == "nt" else "Linux / macOS"),
            11, _MUTED, height=25,
        )
        self.status_bar.add_widget(self.status_text)
        self.status_bar.add_widget(WidgetSpacer())
        self.status_bar.add_widget(self.cursor_text)
        self.status_bar.add_widget(self.platform_text)
        self.root.add_widget(self.status_bar)

        self._on_window_size(Window, Window.size)

    def _build_toolbar(self):
        bar = BoxLayout(
            orientation="horizontal", size_hint=(None, None),
            height=dp(48), padding=(dp(7), dp(5)), spacing=dp(5),
        )
        brand = _label("PyForge", 19, _TEXT, True, width=dp(105))
        bar.add_widget(brand)
        actions = [
            ("New Project", self.new_project, 96),
            ("New File", self.new_file, 78),
            ("Open Project", self.open_project_dialog, 105),
            ("Open File", self.open_file_dialog, 85),
            ("Save", self.save_active, 62),
            ("Run  F5", self.run_active, 82),
            ("Stop", self.stop_run, 62),
            ("Terminal +", self.new_terminal, 96),
            ("Install deps", self.install_requirements, 95),
            ("Git", self.manage_git, 55),
            ("Python", self.manage_interpreters, 72),
            ("Explorer", self.toggle_sidebar, 76),
        ]
        for title, callback, width in actions:
            button = _button(title, callback, width, _ACCENT if title.startswith("Run") else None)
            bar.add_widget(button)
        bar.bind(minimum_width=bar.setter("width"))
        scroller = ScrollView(
            size_hint_y=None, height=dp(48), do_scroll_y=False,
            bar_width=dp(2), scroll_type=["bars", "content"],
        )
        scroller.add_widget(bar)
        return scroller

    def _build_sidebar(self):
        sidebar = BoxLayout(
            orientation="vertical", size_hint_x=None, width=dp(245),
            padding=(dp(6), dp(6)), spacing=dp(5),
        )
        heading = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(4))
        heading.add_widget(_label("EXPLORER", 11, _MUTED, True))
        heading.add_widget(WidgetSpacer())
        heading.add_widget(_button("↻", self.refresh_tree, 34))
        sidebar.add_widget(heading)
        self.project_name_label = _label("No project open", 12, _TEXT, True)
        sidebar.add_widget(self.project_name_label)

        tools = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(4))
        tools.add_widget(_button("+ File", self.new_file, 72))
        tools.add_widget(_button("+ Folder", self.new_folder, 82))
        sidebar.add_widget(tools)

        self.tree_scroll = ScrollView(bar_width=dp(4))
        self.tree = TreeView(
            hide_root=False, indent_level=dp(15), indent_start=dp(8),
            size_hint_y=None, root_options={"text": "Workspace", "font_size": "13sp"},
        )
        self.tree.bind(minimum_height=self.tree.setter("height"))
        self.tree_scroll.add_widget(self.tree)
        sidebar.add_widget(self.tree_scroll)
        return sidebar

    def _build_bottom_panel(self):
        panel = BoxLayout(
            orientation="vertical", size_hint_y=None, height=dp(245),
            padding=(dp(5), dp(4)), spacing=dp(3),
        )
        header_scroll = ScrollView(
            size_hint_y=None, height=dp(34), do_scroll_y=False,
            bar_width=dp(2), scroll_type=["bars", "content"],
        )
        header = BoxLayout(
            size_hint=(None, None), height=dp(34), spacing=dp(4),
        )
        for title, name in (("Run Console", "console"), ("Terminal", "terminal"), ("Problems", "problems")):
            button = _button(title, lambda _b, value=name: self.show_panel(value), 104)
            header.add_widget(button)
        header.add_widget(WidgetSpacer())
        header.add_widget(_button("Ctrl+C", self.interrupt_terminal, 62))
        header.add_widget(_button("Clear", self.clear_panel, 55))
        header.add_widget(_button("Hide", self.hide_bottom_panel, 52))
        header.bind(minimum_width=header.setter("width"))
        header_scroll.add_widget(header)
        self.panel_header = header
        panel.add_widget(header_scroll)

        self.panel_stack = BoxLayout(orientation="vertical")
        panel.add_widget(self.panel_stack)

        self.console_view = _text_input(
            "Run output appears here. Run the active Python file with F5.",
            readonly=True,
        )
        self.console_view.size_hint_y = 1
        self.console_input = _text_input(hint="Send input to the running program, then press Enter.")
        self.console_input.bind(on_text_validate=self._send_run_input)
        console_box = BoxLayout(orientation="vertical", spacing=dp(3))
        console_box.add_widget(self.console_view)
        console_box.add_widget(self.console_input)
        self.console_box = console_box

        self.terminal_output = _text_input(readonly=True)
        self.terminal_output.font_name = "RobotoMono"
        self.terminal_output.font_size = "12sp"
        self.terminal_output.size_hint_y = 1
        self.terminal_input = TerminalCommandInput(
            self, hint_text="Click here and type. Keys are sent directly to the shell.",
            multiline=False, size_hint_y=None, height=dp(40),
            font_size="14sp", background_normal="", background_active="",
            background_color=_PANEL_ALT, foreground_color=_TEXT,
            hint_text_color=_MUTED, cursor_color=(0.45, 0.7, 1, 1),
            padding=(dp(10), dp(9)),
        )
        terminal_box = BoxLayout(orientation="vertical", spacing=dp(3))
        terminal_tabs_scroll = ScrollView(
            size_hint_y=None, height=dp(28), do_scroll_y=False,
            bar_width=dp(2), scroll_type=["bars", "content"],
        )
        self.terminal_tabs_row = BoxLayout(
            size_hint=(None, None), height=dp(28), spacing=dp(3),
        )
        self.terminal_tabs_row.bind(minimum_width=self.terminal_tabs_row.setter("width"))
        terminal_tabs_scroll.add_widget(self.terminal_tabs_row)
        terminal_box.add_widget(terminal_tabs_scroll)
        terminal_box.add_widget(self.terminal_output)
        terminal_box.add_widget(self.terminal_input)
        self.terminal_box = terminal_box

        self.problems_view = _text_input(
            "No problems detected.", readonly=True,
        )
        self.problems_view.size_hint_y = 1
        self.problems_box = BoxLayout(orientation="vertical")
        self.problems_box.add_widget(self.problems_view)

        self._panel_widgets = {
            "console": self.console_box,
            "terminal": self.terminal_box,
            "problems": self.problems_box,
        }
        self.show_panel("console")
        return panel

    def _on_window_size(self, _window, size):
        width = size[0]
        narrow = width < dp(790)
        self._narrow_layout = narrow
        if narrow and self.sidebar.parent is self.workspace:
            self.workspace.remove_widget(self.sidebar)
            self._sidebar_visible = False
        elif not narrow and self.sidebar.parent is None:
            self.workspace.add_widget(self.sidebar, index=0)
            self.sidebar.width = dp(245)
            self._sidebar_visible = True
        if narrow:
            self.sidebar.width = dp(210)
            self.bottom_panel.height = dp(205)
        else:
            self.bottom_panel.height = dp(270)
        self._resize_terminals()

    def toggle_sidebar(self, *_):
        if not self._narrow_layout:
            return
        if self.sidebar.parent is self.workspace:
            self.workspace.remove_widget(self.sidebar)
            self._sidebar_visible = False
        else:
            self.workspace.add_widget(self.sidebar, index=0)
            self.sidebar.width = dp(210)
            self._sidebar_visible = True

    def show_panel(self, name):
        self._panel_name = name
        if not hasattr(self, "panel_stack"):
            return
        self.panel_stack.clear_widgets()
        widget = self._panel_widgets.get(name)
        if widget:
            self.panel_stack.add_widget(widget)
        if name == "terminal":
            self._render_terminal_tabs()

    def hide_bottom_panel(self, *_):
        self.bottom_panel.height = 0

    def show_bottom_panel(self, name=None):
        self.bottom_panel.height = dp(205 if self._narrow_layout else 270)
        if name:
            self.show_panel(name)

    # ------------------------------------------------------------------
    # Welcome and project navigation
    # ------------------------------------------------------------------
    def _show_welcome(self):
        self.editor_host.clear_widgets()
        page = BoxLayout(
            orientation="vertical", padding=(dp(24), dp(24)),
            spacing=dp(12), size_hint=(1, 1),
        )
        page.add_widget(WidgetSpacer())
        page.add_widget(_label("PyForge", 30, _TEXT, True, halign="center", height=dp(48)))
        page.add_widget(_label(
            "A Python workspace for desktop and Android",
            15, _MUTED, halign="center",
        ))
        compact = Window.width < dp(560)
        choices = BoxLayout(
            orientation="vertical" if compact else "horizontal",
            size_hint=(None, None),
            size=(dp(200), dp(132)) if compact else (dp(500), dp(50)),
            spacing=dp(8), pos_hint={"center_x": 0.5},
        )
        choices.add_widget(_button("New Project", self.new_project, 180 if compact else 145, _ACCENT))
        choices.add_widget(_button("Open Project", self.open_project_dialog, 180 if compact else 145))
        choices.add_widget(_button("Open Script", self.open_file_dialog, 180 if compact else 145))
        page.add_widget(choices)
        page.add_widget(_label(
            "Ctrl+S  Save     Ctrl+O  Open     F5  Run     Ctrl+Shift+S  Save As",
            12, _MUTED, halign="center",
        ))
        page.add_widget(WidgetSpacer())
        self.editor_host.add_widget(page)

    def _open_launch_target(self):
        target = self.launch_target
        if not target:
            return
        try:
            target = target.resolve()
            if target.is_dir() or target.suffix.lower() in {".forproj", ".json"}:
                self.open_project(target)
            elif target.is_file():
                self.open_path(target)
        except Exception as exc:
            self.set_status(f"Could not open launch target: {exc}", error=True)

    def open_project_dialog(self, *_):
        start = str(self.current_project or default_projects_dir(self.user_data_dir))
        self._file_picker("Open Project", start, True, False, self.open_project)

    def open_project(self, path):
        try:
            root, manifest, metadata = open_project_root(path)
        except Exception as exc:
            self.show_message("Open project failed", str(exc))
            return
        self.current_project = root
        self.project_manifest = manifest
        self.project_metadata = metadata
        self.project_name_label.text = root.name
        self.refresh_tree()
        entry = metadata.get("entry_point", "main.py")
        entry_path = (root / entry).resolve()
        if root in entry_path.parents or entry_path == root:
            if entry_path.is_file() and entry_path.suffix.lower() == ".py":
                self.open_path(entry_path)
            else:
                self._new_untitled()
        else:
            self._new_untitled()
        self.set_status(f"Project opened: {root}")
        if not self.is_android and not self.terminal_sessions:
            self.new_terminal()

    def open_file_dialog(self, *_):
        start = str(self.current_project or Path.home())
        self._file_picker("Open File", start, False, False, self.open_path)

    def open_path(self, path):
        path = Path(path).expanduser().resolve()
        if not path.is_file():
            self.show_message("Open file failed", f"File does not exist:\n{path}")
            return
        if path.suffix.lower() not in _TEXT_EXTENSIONS and path.name not in {
            ".gitignore", ".env", "Dockerfile", "Makefile",
        }:
            self.show_message("Unsupported file", "PyForge currently opens text and source files.")
            return
        for record in self.open_tabs:
            if record["path"] == path:
                self.activate_tab(record)
                return
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            self.show_message("Could not read file", str(exc))
            return
        record = self._make_tab(path, content)
        self.activate_tab(record)
        if self.current_project is None and not self.is_android:
            self.project_name_label.text = path.parent.name
        self.set_status(f"Opened {path}")

    def _new_untitled(self):
        if self.open_tabs and self.active_tab and self.active_tab["path"] is None:
            return
        record = self._make_tab(None, "# Write your Python code here.\n")
        self.activate_tab(record)

    def _make_tab(self, path, content):
        editor = CodeInput(
            lexer=PythonLexer(), style="monokai", text=content,
            font_name="RobotoMono", font_size="14sp", tab_width=4,
            auto_indent=True, multiline=True, write_tab=False,
            background_color=(0.075, 0.087, 0.11, 1),
            foreground_color=_TEXT, cursor_color=(0.4, 0.7, 1, 1),
            selection_color=(0.2, 0.36, 0.52, 0.8),
            padding=(dp(12), dp(10)),
        )
        editor_container = BoxLayout(orientation="horizontal", spacing=dp(1))
        editor_container.size_hint = (1, 1)
        line_numbers = TextInput(
            text="1",
            readonly=True,
            multiline=True,
            size_hint=(None, 1),
            width=dp(34),
            font_name="RobotoMono",
            font_size="14sp",
            halign="right",
            background_normal="",
            background_active="",
            background_color=(0.06, 0.07, 0.09, 1),
            foreground_color=_MUTED,
            cursor_color=(0, 0, 0, 0),
            selection_color=(0, 0, 0, 0),
            padding=(dp(5), dp(10)),
        )
        editor_container.add_widget(line_numbers)
        editor_container.add_widget(editor)

        record = {
            "path": Path(path).resolve() if path else None,
            "editor": editor,
            "view": editor_container,
            "line_numbers": line_numbers,
            "dirty": False,
            "loading": True,
            "tab_button": None,
        }

        def refresh_line_numbers(*_):
            line_count = max(1, editor.text.count("\n") + 1)
            line_numbers.text = "\n".join(str(number) for number in range(1, line_count + 1))
            line_numbers.width = dp(22 + len(str(line_count)) * 11)
            line_numbers.scroll_y = editor.scroll_y

        editor.bind(text=refresh_line_numbers)
        editor.bind(scroll_y=lambda _widget, value: setattr(line_numbers, "scroll_y", value))
        editor.bind(text=lambda _widget, _value, item=record: self._on_editor_changed(item))
        editor.bind(cursor=lambda _widget, _value, item=record: self._update_cursor(item))
        refresh_line_numbers()
        record["loading"] = False
        self.open_tabs.append(record)
        self._render_tabs()
        return record

    def activate_tab(self, record):
        if record not in self.open_tabs:
            return
        self.active_tab = record
        self.editor_host.clear_widgets()
        self.editor_host.add_widget(record["view"])
        self._render_tabs()
        self._update_cursor(record)

    def _render_tabs(self):
        if not hasattr(self, "tabs_bar"):
            return
        self.tabs_bar.clear_widgets()
        for record in self.open_tabs:
            name = record["path"].name if record["path"] else "Untitled.py"
            if record["dirty"]:
                name += " •"
            active = record is self.active_tab
            item = BoxLayout(size_hint=(None, 1), width=dp(max(115, min(220, len(name) * 9 + 36))), spacing=dp(1))
            activate = _button(name, lambda _b, item=record: self.activate_tab(item), None, _ACCENT if active else _PANEL_ALT)
            close = _button("×", lambda _b, item=record: self.close_tab(item), 30)
            item.add_widget(activate)
            item.add_widget(close)
            self.tabs_bar.add_widget(item)

    def _on_editor_changed(self, record):
        if record.get("loading"):
            return
        record["dirty"] = True
        self._render_tabs()
        self.set_status("Unsaved changes")

    def _update_cursor(self, record):
        if record is not self.active_tab:
            return
        try:
            row, column = record["editor"].cursor
            self.cursor_text.text = f"Ln {row + 1}, Col {column + 1}"
        except Exception:
            pass

    def close_tab(self, record):
        if record["dirty"]:
            self._confirm_dialog(
                "Unsaved changes",
                f"Save changes to {record['path'].name if record['path'] else 'Untitled.py'}?",
                lambda: self._finish_close_tab(record, "save"),
                lambda: self._finish_close_tab(record, "discard"),
            )
            return
        self._finish_close_tab(record, "discard")

    def _finish_close_tab(self, record, mode):
        if mode == "save":
            if not self.save_record(record):
                return
        if record in self.open_tabs:
            self.open_tabs.remove(record)
        was_active = self.active_tab is record
        if record.get("view") and record["view"].parent:
            record["view"].parent.remove_widget(record["view"])
        elif record["editor"].parent:
            record["editor"].parent.remove_widget(record["editor"])
        if was_active:
            self.active_tab = None
            if self.open_tabs:
                self.activate_tab(self.open_tabs[-1])
            else:
                self._show_welcome()
        self._render_tabs()

    # ------------------------------------------------------------------
    # File and project creation
    # ------------------------------------------------------------------
    def new_project(self, *_):
        if self._creating_project:
            return
        panel = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(7))
        name = _text_input(hint="Project name")
        location = _text_input(str(default_projects_dir(self.user_data_dir)))
        interpreter_items = []
        choices = []
        interpreter = Spinner(
            text="Scanning installed interpreters…",
            values=(), size_hint_y=None, height=dp(40),
            background_normal="", background_color=_PANEL_ALT, color=_TEXT,
        )
        venv_row = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
        venv_check = CheckBox(size_hint=(None, 1), width=dp(34), active=not self.is_android)
        venv_row.add_widget(venv_check)
        venv_row.add_widget(_label("Create a .venv virtual environment", 12, _MUTED))
        buttons = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(7))
        create = _button("Create Project", None, 145, _ACCENT)
        cancel = _button("Cancel", None, 90)
        buttons.add_widget(WidgetSpacer())
        buttons.add_widget(cancel)
        buttons.add_widget(create)
        panel.add_widget(_label("Project name", 12, _MUTED))
        panel.add_widget(name)
        panel.add_widget(_label("Parent folder", 12, _MUTED))
        panel.add_widget(location)
        panel.add_widget(_label("Python interpreter", 12, _MUTED))
        if not self.is_android:
            panel.add_widget(interpreter)
            panel.add_widget(venv_row)
        else:
            panel.add_widget(_label("Android uses the Python runtime bundled with this app.", 12, _MUTED))
        panel.add_widget(buttons)
        popup = self._popup("New Project", panel, (0.92, 0.75))
        cancel.bind(on_release=lambda *_: popup.dismiss())

        def submit(*_):
            project_name = name.text.strip()
            try:
                parent = Path(location.text).expanduser()
                selected = self.selected_interpreter
                if interpreter_items and not self.is_android:
                    index = choices.index(interpreter.text) if interpreter.text in choices else 0
                    selected = interpreter_items[index]["path"]
                if not project_name:
                    raise ProjectError("Enter a project name.")
                if not parent.is_dir():
                    raise ProjectError("Choose an existing parent folder.")
            except Exception as exc:
                self.show_message("Project details", str(exc))
                return

            if (parent / project_name).exists():
                self.show_message("Project already exists", "Choose another name or open the existing folder.")
                return

            self._creating_project = True
            create.disabled = True
            create.text = "Creating…"

            def work():
                try:
                    result = create_project(
                        parent, project_name, selected,
                        create_venv=venv_check.active and not self.is_android,
                    )
                    Clock.schedule_once(lambda _dt: done(result, None), 0)
                except Exception as exc:
                    Clock.schedule_once(
                        lambda _dt, error=exc: done(None, error), 0
                    )

            def done(result, error):
                self._creating_project = False
                if error:
                    create.disabled = False
                    create.text = "Create Project"
                    self.show_message("Project creation failed", str(error))
                    return
                popup.dismiss()
                self.open_project(result["destination"])
                self.set_status(f"Created project {project_name}")

            self._project_build_thread = threading.Thread(
                target=work, daemon=True, name="PyForge-Project-Creator"
            )
            self._project_build_thread.start()

        create.bind(on_release=submit)
        popup.open()

        if not self.is_android:
            interpreter.disabled = True

            def scan_done(found, error):
                interpreter.disabled = False
                if error:
                    interpreter.text = "Interpreter scan failed"
                    self.set_status(f"Python scan failed: {error}", error=True)
                    return
                interpreter_items[:] = found
                choices[:] = [
                    f'{item["label"]}  |  {item["path"]}'
                    for item in found
                ]
                interpreter.values = choices
                preferred = self.selected_interpreter or sys.executable
                selected_choice = next(
                    (
                        label for label, item in zip(choices, interpreter_items)
                        if item["path"] == preferred
                    ),
                    choices[0] if choices else "No desktop interpreter found",
                )
                interpreter.text = selected_choice

            def scan_worker():
                try:
                    found = discover_interpreters()
                    Clock.schedule_once(lambda _dt, result=found: scan_done(result, None), 0)
                except Exception as exc:
                    Clock.schedule_once(
                        lambda _dt, error=exc: scan_done([], error), 0
                    )

            threading.Thread(
                target=scan_worker, daemon=True, name="PyForge-New-Project-Interpreter-Scan"
            ).start()

    def new_file(self, *_):
        if not self.current_project:
            self._new_untitled()
            return
        self._text_prompt("New file", "File name (example: utils.py)", "new_file")

    def new_folder(self, *_):
        if not self.current_project:
            self.show_message("No project", "Open or create a project first.")
            return
        self._text_prompt("New folder", "Folder name", "new_folder")

    def _text_prompt(self, title, hint, action):
        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        field = _text_input(hint=hint)
        buttons = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
        ok = _button("Create", None, 90, _ACCENT)
        cancel = _button("Cancel", None, 90)
        buttons.add_widget(WidgetSpacer())
        buttons.add_widget(cancel)
        buttons.add_widget(ok)
        panel.add_widget(field)
        panel.add_widget(buttons)
        popup = self._popup(title, panel, (0.86, 0.34))
        cancel.bind(on_release=lambda *_: popup.dismiss())

        def submit(*_):
            value = field.text.strip()
            if not value or Path(value).name != value or value in {".", ".."}:
                self.show_message(title, "Enter a simple name without a folder path.")
                return
            base = self.current_project
            target = base / value
            try:
                if action == "new_file":
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch(exist_ok=False)
                    popup.dismiss()
                    self.refresh_tree()
                    self.open_path(target)
                else:
                    target.mkdir(parents=False, exist_ok=False)
                    popup.dismiss()
                    self.refresh_tree()
            except FileExistsError:
                self.show_message(title, "An item with that name already exists.")
            except OSError as exc:
                self.show_message(title, str(exc))
        ok.bind(on_release=submit)
        popup.open()

    # ------------------------------------------------------------------
    # File picker / saving
    # ------------------------------------------------------------------
    def _file_picker(self, title, start, directories, save, callback):
        start_path = Path(start).expanduser()
        if not start_path.is_dir():
            start_path = start_path.parent
        if not start_path.exists():
            start_path = Path.home() if not self.is_android else Path(self.user_data_dir)
        panel = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(6))
        path_field = _text_input(str(start_path))
        chooser = FileChooserListView(
            path=str(start_path), dirselect=directories,
            filters=[] if directories else ["*.py", "*.pyw", "*.txt", "*.md", "*.json", "*.toml", "*.yaml", "*.yml", "*.html", "*.css", "*.js", "*.sql", "*.sh"],
        )
        chooser.bind(selection=lambda _chooser, selection: path_field.setter("text")(path_field, selection[0]) if selection else None)
        panel.add_widget(path_field)
        panel.add_widget(chooser)
        buttons = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        choose = _button("Save" if save else ("Select Folder" if directories else "Open"), None, 115, _ACCENT)
        cancel = _button("Cancel", None, 90)
        buttons.add_widget(WidgetSpacer())
        buttons.add_widget(cancel)
        buttons.add_widget(choose)
        panel.add_widget(buttons)
        popup = self._popup(title, panel, (0.96, 0.92))
        cancel.bind(on_release=lambda *_: popup.dismiss())

        def accept(*_):
            raw = path_field.text.strip()
            if chooser.selection and not save:
                raw = chooser.selection[0]
            if not raw:
                return
            selected = Path(raw).expanduser()
            if directories and selected.is_file():
                selected = selected.parent
            if not save and not selected.exists():
                self.show_message(title, f"Path does not exist: {selected}")
                return
            popup.dismiss()
            callback(selected)
        choose.bind(on_release=accept)
        popup.open()

    def save_active(self, *_):
        return self.save_record(self.active_tab) if self.active_tab else False

    def save_record(self, record):
        if record is None:
            return False
        path = record["path"]
        if path is None:
            self.save_as(record)
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(record["editor"].text, encoding="utf-8", newline="\n")
        except OSError as exc:
            self.show_message("Save failed", str(exc))
            return False
        record["path"] = path.resolve()
        record["dirty"] = False
        self._render_tabs()
        self.set_status(f"Saved {path}")
        return True

    def save_as(self, record=None):
        record = record or self.active_tab
        if record is None:
            return False
        current = record["path"]
        default = str(current or ((self.current_project or Path.home()) / "untitled.py"))
        panel = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(7))
        field = _text_input(default)
        panel.add_widget(_label("File path", 12, _MUTED))
        panel.add_widget(field)
        buttons = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
        save = _button("Save", None, 90, _ACCENT)
        cancel = _button("Cancel", None, 90)
        buttons.add_widget(WidgetSpacer())
        buttons.add_widget(cancel)
        buttons.add_widget(save)
        panel.add_widget(buttons)
        popup = self._popup("Save As", panel, (0.9, 0.3))
        cancel.bind(on_release=lambda *_: popup.dismiss())

        def accept(*_):
            raw_path = field.text.strip()
            if not raw_path:
                return
            path = Path(raw_path).expanduser()
            if path.suffix.lower() != ".py" and not path.suffix:
                path = path.with_suffix(".py")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(record["editor"].text, encoding="utf-8", newline="\n")
            except OSError as exc:
                self.show_message("Save failed", str(exc))
                return
            record["path"] = path.resolve()
            record["dirty"] = False
            self._render_tabs()
            popup.dismiss()
            self.set_status(f"Saved {path}")
        save.bind(on_release=accept)
        popup.open()
        return True

    # ------------------------------------------------------------------
    # Run, stop, syntax diagnostics
    # ------------------------------------------------------------------
    def run_active(self, *_):
        record = self.active_tab
        if record is None:
            self.show_message("Nothing to run", "Open a Python file first.")
            return
        path = record["path"]
        if path is None:
            if not self.save_record(record):
                return
            path = record["path"]
        elif record["dirty"] and not self.save_record(record):
            return
        if path.suffix.lower() not in {".py", ".pyw"}:
            self.show_message("Not a Python file", "Run is available for Python files.")
            return
        issues = parse_python(record["editor"].text, str(path))
        if issues:
            self.show_problems(issues)
            return
        if self.is_android and self.android_runner and self.android_runner.thread and self.android_runner.thread.is_alive():
            self.show_message("Python is still running", "Stop the current run before starting another.")
            return
        if (self.run_session and self.run_session.process and
                self.run_session.process.poll() is None):
            self.show_message("Python is still running", "Stop the current run before starting another.")
            return

        self.console_view.text = f"▶  {path.name}\n"
        self.show_bottom_panel("console")
        self.console_input.disabled = False
        self.set_status(f"Running {path.name}…")

        if self.is_android:
            def output(value, is_error=False):
                Clock.schedule_once(lambda _dt: self._append_console(value, is_error), 0)
            def finished(code):
                Clock.schedule_once(lambda _dt: self._run_finished(code), 0)
            try:
                self.android_runner = AndroidScriptRunner(path, output, finished).start()
            except Exception as exc:
                self._append_console(f"{exc}\n", True)
            return

        project_root = self.current_project
        if project_root is not None and not (path == project_root or project_root in path.parents):
            project_root = None
        interpreter = interpreter_for_project(
            project_root,
            self.project_metadata if project_root else None,
            override=self.selected_interpreter,
        )
        try:
            self.run_session = PythonProcess(
                interpreter, path,
                project_root or path.parent,
                lambda value, is_error=False: Clock.schedule_once(
                    lambda _dt: self._append_console(value, is_error), 0
                ),
                lambda code: Clock.schedule_once(lambda _dt: self._run_finished(code), 0),
            ).start()
        except Exception as exc:
            self._append_console(f"Could not start Python: {exc}\n", True)

    def _append_console(self, value, is_error=False):
        self.console_view.text += value
        self.console_view.cursor = (0, max(0, len(self.console_view.text.splitlines()) - 1))
        if is_error:
            self.set_status("Program wrote to stderr", error=True)

    def _run_finished(self, code):
        self._append_console(f"\n[Process exited with code {code}]\n", code != 0)
        self.set_status(f"Process exited with code {code}", error=code != 0)

    def _send_run_input(self, *_):
        value = self.console_input.text
        self.console_input.text = ""
        if self.is_android and self.android_runner:
            self.android_runner.send_input(value)
        elif self.run_session:
            if not self.run_session.send_input(value):
                self.set_status("The running program is not waiting for input.")

    def stop_run(self, *_):
        if self.is_android and self.android_runner:
            self.android_runner.stop()
            self.set_status("Cancellation requested. Python code is not a separate process.")
        elif self.run_session:
            self.run_session.stop()
            self.set_status("Stopping Python process…")

    def show_problems(self, issues):
        if not issues:
            self.problems_view.text = "No problems detected."
        else:
            self.problems_view.text = "\n".join(
                f'{item["severity"].upper()}  {item["filename"]}:{item["line"]}:{item["column"]}  {item["message"]}'
                for item in issues
            )
        self.show_bottom_panel("problems")

    # ------------------------------------------------------------------
    # Integrated terminal
    # ------------------------------------------------------------------
    def new_terminal(self, *_):
        if self.is_android:
            self.show_panel("terminal")
            self.show_message(
                "System terminal unavailable",
                "Android apps do not receive a general-purpose shell. Use Run Console for Python programs. The integrated shell is available on Windows and Linux.",
            )
            return
        cwd = self.current_project or Path.home()
        rows, columns = self._terminal_dimensions()
        item = {
            "session": None,
            "screen": None,
            "stream": None,
            "name": f"Terminal {len(self.terminal_sessions) + 1}",
            "cwd": str(cwd),
            "closed": False,
        }
        try:
            import pyte
            item["screen"] = pyte.HistoryScreen(columns, rows, history=2000, ratio=0.5)
            item["stream"] = pyte.Stream(item["screen"])
        except Exception:
            item["screen"] = None
        try:
            session = TerminalSession(
                cwd, lambda value, entry=item: self._terminal_output(entry, value),
                lambda code, entry=item: self._terminal_exited(entry, code),
                rows=rows, columns=columns,
            ).start()
            item["session"] = session
            self.terminal_sessions.append(item)
            self.active_terminal = item
            self._render_terminal_tabs()
            self.show_bottom_panel("terminal")
            self.terminal_output.text = ""
            self.set_status(f"Terminal started in {cwd}")
            Clock.schedule_once(lambda _dt: setattr(self.terminal_input, "focus", True), 0)
        except (OSError, TerminalUnavailable) as exc:
            self.show_message("Terminal could not start", str(exc))

    def _terminal_output(self, item, value):
        def render(_dt):
            if item["screen"] is not None:
                try:
                    item["stream"].feed(value)
                    screen = item["screen"]
                    history_lines = []
                    for line in getattr(screen.history, "top", ()):
                        try:
                            history_lines.append("".join(
                                line.get(column, screen.default_char).data
                                for column in range(screen.columns)
                            ).rstrip())
                        except Exception:
                            history_lines = []
                            break
                    item["display"] = "\n".join(
                        history_lines + list(screen.display)
                    ).rstrip()
                except Exception:
                    item["display"] = _ANSI_ESCAPE.sub("", value)
            else:
                previous = item.get("display", "")
                item["display"] = (previous + _ANSI_ESCAPE.sub("", value))[-30000:]
            if item is self.active_terminal:
                self.terminal_output.text = item.get("display", "")
                self.terminal_output.cursor = (0, max(0, len(self.terminal_output.text.splitlines()) - 1))
        Clock.schedule_once(render, 0)

    def _terminal_exited(self, item, code):
        item["closed"] = True
        item["exit_code"] = code
        Clock.schedule_once(
            lambda _dt: self._terminal_output(item, f"\n[Terminal exited: {code}]\n"), 0
        )
        Clock.schedule_once(lambda _dt: self._render_terminal_tabs(), 0)

    def _render_terminal_tabs(self):
        if not hasattr(self, "terminal_tabs_row"):
            return
        self.terminal_tabs_row.clear_widgets()
        for item in self.terminal_sessions:
            active = item is self.active_terminal
            self.terminal_tabs_row.add_widget(
                _button(item["name"], lambda _b, entry=item: self.select_terminal(entry),
                        104, _ACCENT if active else _PANEL_ALT)
            )
            self.terminal_tabs_row.add_widget(
                _button("×", lambda _b, entry=item: self.close_terminal(entry), 28)
            )
        if self.active_terminal:
            self.terminal_output.text = self.active_terminal.get("display", "")

    def select_terminal(self, item):
        self.active_terminal = item
        self.terminal_output.text = item.get("display", "")
        self._render_terminal_tabs()
        self.show_bottom_panel("terminal")

    def close_terminal(self, item):
        session = item.get("session")
        if session:
            session.close()
        if item in self.terminal_sessions:
            self.terminal_sessions.remove(item)
        if self.active_terminal is item:
            self.active_terminal = self.terminal_sessions[-1] if self.terminal_sessions else None
        self._render_terminal_tabs()

    def _terminal_text_input(self, value):
        if not self.active_terminal or not self.active_terminal.get("session"):
            return
        try:
            self.active_terminal["session"].write(value)
        except Exception as exc:
            self.set_status(f"Terminal input failed: {exc}", error=True)

    def _terminal_key_down(self, widget, keycode, text, modifiers):
        key = keycode[1].lower() if isinstance(keycode, (tuple, list)) else str(keycode).lower()
        sequences = {
            "enter": "\\r", "numpadenter": "\\r",
            "backspace": "\\x7f", "delete": "\\x1b[3~",
            "left": "\\x1b[D", "right": "\\x1b[C",
            "up": "\\x1b[A", "down": "\\x1b[B",
            "home": "\\x1b[H", "end": "\\x1b[F",
            "pageup": "\\x1b[5~", "pagedown": "\\x1b[6~",
            "insert": "\\x1b[2~", "tab": "\\t", "escape": "\\x1b",
        }
        if "ctrl" in modifiers and "shift" in modifiers and key == "c":
            selected = self.terminal_output.selection_text
            if selected:
                Clipboard.copy(selected)
            return True
        if "ctrl" in modifiers and "shift" in modifiers and key == "v":
            pasted = Clipboard.paste()
            if pasted:
                self._terminal_text_input(pasted)
            return True
        if "ctrl" in modifiers and key == "c":
            self.interrupt_terminal()
            return True
        if "ctrl" in modifiers and key == "v":
            pasted = Clipboard.paste()
            if pasted:
                self._terminal_text_input(pasted)
            return True
        if "ctrl" in modifiers and key == "d":
            self._terminal_text_input("\\x04")
            return True
        if "ctrl" in modifiers and key == "z":
            self._terminal_text_input("\\x1a")
            return True
        if "ctrl" in modifiers and len(key) == 1 and "a" <= key <= "z":
            self._terminal_text_input(chr(ord(key) - 96))
            return True
        if "shift" in modifiers and key == "tab":
            self._terminal_text_input("\\x1b[Z")
            return True
        function_keys = {
            "f1": "\\x1bOP", "f2": "\\x1bOQ",
            "f3": "\\x1bOR", "f4": "\\x1bOS",
            "f5": "\\x1b[15~", "f6": "\\x1b[17~",
            "f7": "\\x1b[18~", "f8": "\\x1b[19~",
            "f9": "\\x1b[20~", "f10": "\\x1b[21~",
            "f11": "\\x1b[23~", "f12": "\\x1b[24~",
        }
        if key in function_keys:
            self._terminal_text_input(function_keys[key])
            return True
        if key in sequences:
            self._terminal_text_input(sequences[key])
            return True
        # Printable Unicode is forwarded by the widget's key/text-input path.
        return False

    def interrupt_terminal(self, *_):
        if self.active_terminal and self.active_terminal.get("session"):
            self.active_terminal["session"].interrupt()
            self.set_status("Interrupt sent to terminal")

    def _terminal_dimensions(self):
        width = max(dp(1), getattr(self, "terminal_output", None).width if hasattr(self, "terminal_output") else Window.width)
        height = max(dp(1), getattr(self, "terminal_output", None).height if hasattr(self, "terminal_output") else dp(200))
        columns = max(30, int(width / dp(7.5)))
        rows = max(8, int(height / dp(18)))
        return rows, columns

    def _resize_terminals(self):
        rows, columns = self._terminal_dimensions()
        for item in self.terminal_sessions:
            session = item.get("session")
            if session:
                session.resize(rows, columns)
            screen = item.get("screen")
            if screen:
                try:
                    screen.resize(lines=rows, columns=columns)
                except TypeError:
                    screen.resize(rows, columns)

    # ------------------------------------------------------------------
    # Explorer and utilities
    # ------------------------------------------------------------------
    def refresh_tree(self, *_):
        if not hasattr(self, "tree"):
            return
        self.tree_scroll.remove_widget(self.tree)
        self.tree = TreeView(
            hide_root=False, indent_level=dp(15), indent_start=dp(8),
            size_hint_y=None, root_options={"text": "Workspace", "font_size": "13sp"},
        )
        self.tree.bind(minimum_height=self.tree.setter("height"))
        self.tree_scroll.add_widget(self.tree)
        root = self.tree.root
        if not self.current_project:
            root.text = "No project open"
            return
        root.text = self.current_project.name
        root.path = self.current_project
        root.is_dir = True
        self._populate_tree(root, self.current_project, 0)

    def _populate_tree(self, parent, folder, depth):
        if depth >= 5:
            return
        try:
            entries = sorted(
                folder.iterdir(),
                key=lambda item: (not item.is_dir(), item.name.lower()),
            )
        except OSError:
            return
        for path in entries:
            if path.name in {".git", ".venv", "venv", "__pycache__", ".idea", ".pytest_cache"}:
                continue
            if path.suffix == ".forproj" or path.suffix == ".pyc":
                continue
            node = ProjectTreeNode(
                self, path, text=("▸ " if path.is_dir() else "  ") + path.name,
                is_open=False, color=_TEXT if path.is_dir() else _MUTED,
                font_size="12sp",
            )
            self.tree.add_node(node, parent)
            if path.is_dir():
                self._populate_tree(node, path, depth + 1)

    def clear_panel(self, *_):
        if self._panel_name == "terminal" and self.active_terminal:
            item = self.active_terminal
            if item["screen"] is not None:
                item["screen"].reset()
                history = getattr(item["screen"], "history", None)
                if history is not None:
                    for name in ("top", "bottom"):
                        collection = getattr(history, name, None)
                        if hasattr(collection, "clear"):
                            collection.clear()
            item["display"] = ""
            self.terminal_output.text = ""
        elif self._panel_name == "problems":
            self.problems_view.text = "No problems detected."
        else:
            self.console_view.text = ""

    def install_requirements(self, *_):
        if not self.current_project:
            self.show_message("No project", "Open a project first.")
            return
        if self.is_android:
            self.show_message("Package installation", "Android dependencies must be bundled into the APK. Runtime pip installation is not enabled.")
            return
        requirements = self.current_project / "requirements.txt"
        if not requirements.is_file():
            self.show_message("No requirements file", "This project has no requirements.txt.")
            return
        self.new_terminal()
        if self.active_terminal:
            interpreter = interpreter_for_project(self.current_project, self.project_metadata)
            quoted = subprocess_quote(interpreter)
            req = subprocess_quote(str(requirements))
            command = f"{quoted} -m pip install -r {req}"
            self.active_terminal["session"].write(command + "\n")

    def _open_external_url(self, url):
        if self.is_android:
            try:
                from jnius import autoclass
                Intent = autoclass("android.content.Intent")
                Uri = autoclass("android.net.Uri")
                Activity = autoclass("org.kivy.android.PythonActivity")
                intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                Activity.mActivity.startActivity(intent)
            except Exception as exc:
                self.show_message("Could not open browser", str(exc))
            return
        import webbrowser
        webbrowser.open(url)

    def show_python_release_catalog(self, *_):
        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(7))
        panel.add_widget(_label(
            f"Bundled app runtime: Python {sys.version.split()[0]}",
            12, _TEXT, True, height=dp(30),
        ))
        if self.is_android:
            note_text = (
                "Android keeps using the Python runtime bundled in this APK. "
                "This catalog browses official releases but cannot replace that runtime."
            )
        else:
            note_text = (
                "Browse published CPython releases. Open a release page for official downloads. "
                "Install a version separately, then refresh installed interpreters."
            )
        panel.add_widget(_label(note_text, 11, _MUTED, height=dp(64)))
        picker = Spinner(
            text="Loading Python releases…", values=(),
            size_hint_y=None, height=dp(42),
            background_normal="", background_color=_PANEL_ALT, color=_TEXT,
        )
        panel.add_widget(picker)
        details = _label("Release details will appear here.", 11, _MUTED, height=dp(68))
        panel.add_widget(details)
        status = _label("Loading official Python release metadata…", 11, _MUTED)
        panel.add_widget(status)
        controls = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(5))
        refresh = _button("Refresh", None, 82)
        open_page = _button("Open release page", None, 145, _ACCENT)
        close = _button("Close", None, 72)
        controls.add_widget(refresh)
        controls.add_widget(open_page)
        controls.add_widget(WidgetSpacer())
        controls.add_widget(close)
        panel.add_widget(controls)
        popup = self._popup("Python Release Catalog", panel, (0.95, 0.76))
        releases = []
        labels = []

        def update_details(*_):
            try:
                release = releases[labels.index(picker.text)]
            except (ValueError, IndexError):
                details.text = "Select a published release."
                return
            details.text = (
                f"{release['kind']}  •  {release['lifecycle']} lifecycle\n"
                f"{release['stage']}\nReleased: {release['date'] or 'date unavailable'}"
            )

        picker.bind(text=update_details)

        def finish_load(found, error):
            refresh.disabled = False
            if error is not None:
                status.text = f"Could not load catalog: {error}"
                status.color = _RED
                return
            releases[:] = found
            labels[:] = [
                f"Python {item['version']}  |  {item['stage']}  |  {item['date']}"
                for item in found
            ]
            picker.values = labels
            picker.text = labels[0] if labels else "No published releases found"
            status.text = f"Loaded {len(found)} published release entries from python.org."
            status.color = _MUTED
            update_details()

        def load(*_):
            refresh.disabled = True
            status.text = "Connecting to python.org…"
            status.color = _MUTED

            def worker():
                try:
                    result = fetch_python_releases()
                    Clock.schedule_once(
                        lambda _dt, data=result: finish_load(data, None), 0
                    )
                except Exception as exc:
                    Clock.schedule_once(
                        lambda _dt, error=exc: finish_load([], error), 0
                    )

            self._python_catalog_thread = threading.Thread(
                target=worker, daemon=True, name="PyForge-Python-Release-Catalog"
            )
            self._python_catalog_thread.start()

        def open_selected(*_):
            try:
                release = releases[labels.index(picker.text)]
                self._open_external_url(python_release_url(release))
            except (ValueError, IndexError):
                self.show_message("No release selected", "Choose a Python release first.")
            except Exception as exc:
                self.show_message("Could not open release page", str(exc))

        refresh.bind(on_release=load)
        open_page.bind(on_release=open_selected)
        close.bind(on_release=lambda *_: popup.dismiss())
        popup.open()
        load()

    def manage_git(self, *_):
        if not self.current_project:
            self.show_message("No project open", "Open a project before using Git.")
            return

        root = str(self.current_project)
        panel = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(5))
        scroll = ScrollView(do_scroll_x=False, bar_width=dp(3))
        body = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(5))
        body.bind(minimum_height=body.setter("height"))
        scroll.add_widget(body)
        panel.add_widget(scroll)

        status = _label("Checking repository…", 11, _MUTED)
        body.add_widget(status)
        status_view = _text_input("No repository information loaded.", multiline=True, readonly=True)
        status_view.height = dp(125)
        body.add_widget(status_view)

        first_actions = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        refresh_button = _button("Refresh", None, 82)
        init_button = _button("Initialize", None, 92)
        stage_button = _button("Stage all", None, 92)
        unstage_button = _button("Unstage all", None, 100)
        first_actions.add_widget(refresh_button)
        first_actions.add_widget(init_button)
        body.add_widget(first_actions)
        second_actions = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        second_actions.add_widget(stage_button)
        second_actions.add_widget(unstage_button)
        body.add_widget(second_actions)

        body.add_widget(_label("Commit", 12, _TEXT, True))
        message_field = _text_input(hint="Commit message")
        name_field = _text_input(hint="Author name")
        email_field = _text_input(hint="Author email")
        if self.settings_store is not None and self.settings_store.exists("git_identity"):
            identity = self.settings_store.get("git_identity")
            name_field.text = identity.get("name", "")
            email_field.text = identity.get("email", "")
        body.add_widget(message_field)
        identity_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        identity_row.add_widget(name_field)
        identity_row.add_widget(email_field)
        body.add_widget(identity_row)
        commit_button = _button("Commit staged changes", None, None, _ACCENT)
        body.add_widget(commit_button)

        body.add_widget(_label("Branches", 12, _TEXT, True))
        branch_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        branch_picker = Spinner(
            text="No branches", values=(),
            background_normal="", background_color=_PANEL_ALT, color=_TEXT,
        )
        branch_name = _text_input(hint="New branch name")
        branch_row.add_widget(branch_picker)
        branch_row.add_widget(branch_name)
        body.add_widget(branch_row)
        branch_actions = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        create_branch_button = _button("Create + switch", None, 130)
        switch_branch_button = _button("Switch branch", None, 120)
        branch_actions.add_widget(create_branch_button)
        branch_actions.add_widget(switch_branch_button)
        body.add_widget(branch_actions)

        body.add_widget(_label("Remote", 12, _TEXT, True))
        remote_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        remote_name = _text_input("origin", hint="Remote name")
        remote_url = _text_input(hint="HTTPS or SSH remote URL")
        remote_row.add_widget(remote_name)
        remote_row.add_widget(remote_url)
        body.add_widget(remote_row)
        add_remote_button = _button("Add remote", None, None)
        body.add_widget(add_remote_button)
        remote_picker = Spinner(
            text="No remotes", values=("No remotes",),
            background_normal="", background_color=_PANEL_ALT, color=_TEXT,
        )
        body.add_widget(remote_picker)
        credentials_row = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        remote_user = _text_input(hint="Username, if required")
        remote_token = _text_input(hint="Access token, used once")
        remote_token.password = True
        credentials_row.add_widget(remote_user)
        credentials_row.add_widget(remote_token)
        body.add_widget(credentials_row)
        remote_actions = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(5))
        pull_button = _button("Pull", None, 88)
        push_button = _button("Push", None, 88)
        remote_actions.add_widget(pull_button)
        remote_actions.add_widget(push_button)
        body.add_widget(remote_actions)

        body.add_widget(_label("Recent commits", 12, _TEXT, True))
        history_view = _text_input("No commits yet.", multiline=True, readonly=True)
        history_view.height = dp(115)
        body.add_widget(history_view)
        close_button = _button("Close", None, 80)
        body.add_widget(close_button)

        popup = self._popup("Git", panel, (0.97, 0.9))
        busy = {"value": False}
        controls = [
            refresh_button, init_button, stage_button, unstage_button,
            commit_button, create_branch_button, switch_branch_button,
            add_remote_button, pull_button, push_button,
        ]

        def apply_snapshot(data):
            snapshot = data["status"]
            lines = [
                f"Repository: {snapshot['root']}",
                f"Branch: {snapshot['branch']}",
                f"Staged: {len(snapshot['staged'])}   Modified: {len(snapshot['unstaged'])}   Untracked: {len(snapshot['untracked'])}",
                "",
            ]
            lines.extend(
                f"[STAGED {item['change']}] {item['path']}"
                for item in snapshot["staged"]
            )
            lines.extend(f"[MODIFIED] {item}" for item in snapshot["unstaged"])
            lines.extend(f"[UNTRACKED] {item}" for item in snapshot["untracked"])
            status_view.text = "\n".join(lines)
            status.text = f"Git repository ready • {snapshot['branch']}"
            status.color = _GREEN
            branches = data["branches"]
            branch_picker.values = branches
            branch_picker.text = (
                snapshot["branch"] if snapshot["branch"] in branches
                else (branches[0] if branches else "No branches")
            )
            remotes = data["remotes"]
            names = [item["name"] for item in remotes]
            remote_picker.values = names or ("No remotes",)
            remote_picker.text = names[0] if names else "No remotes"
            if remotes:
                selected_remote = next(
                    (item for item in remotes if item["name"] == remote_picker.text),
                    remotes[0],
                )
                remote_name.text = selected_remote["name"]
                remote_url.text = selected_remote["url"]
            history_view.text = "\n".join(
                f"{item['id']}  {item['message']}\n    {item['author']}"
                for item in data["history"]
            ) or "No commits yet."

        def finish_action(label, result, error, callback):
            busy["value"] = False
            for control in controls:
                control.disabled = False
            remote_token.text = ""
            if error is not None:
                status.text = f"{label} failed: {error}"
                status.color = _RED
                return
            status.text = f"{label} complete."
            status.color = _GREEN
            if callback:
                callback(result)

        def run_action(label, operation, callback=None):
            if busy["value"]:
                return
            busy["value"] = True
            for control in controls:
                control.disabled = True
            status.text = f"{label}…"
            status.color = _MUTED

            def worker():
                try:
                    result = operation()
                    error = None
                except Exception as exc:
                    result = None
                    error = exc
                Clock.schedule_once(
                    lambda _dt, value=result, failure=error: finish_action(
                        label, value, failure, callback
                    ),
                    0,
                )

            self._git_thread = threading.Thread(
                target=worker, daemon=True, name="PyForge-Git-Operation"
            )
            self._git_thread.start()

        def refresh_data(*_):
            def worker_operation():
                return {
                    "status": repository_status(root),
                    "branches": list_branches(root),
                    "remotes": list_remotes(root),
                    "history": recent_history(root),
                }
            run_action("Refreshing Git state", worker_operation, apply_snapshot)

        def after_change(_result=None):
            refresh_data()

        def initialize(*_):
            run_action("Initializing repository", lambda: init_repository(root), after_change)

        def stage(*_):
            run_action("Staging project files", lambda: stage_all(root), after_change)

        def unstage(*_):
            run_action("Unstaging changes", lambda: unstage_all(root), after_change)

        def commit(*_):
            message = message_field.text.strip()
            author = name_field.text.strip()
            email = email_field.text.strip()
            if self.settings_store is not None and author and email:
                self.settings_store.put("git_identity", name=author, email=email)
            run_action(
                "Creating commit",
                lambda: commit_changes(root, message, author, email),
                after_change,
            )

        def create_new_branch(*_):
            name = branch_name.text.strip()
            run_action("Creating branch", lambda: create_branch(root, name), after_change)

        def switch_existing_branch(*_):
            name = branch_picker.text.strip()
            run_action("Switching branch", lambda: switch_branch(root, name), after_change)

        def add_new_remote(*_):
            name = remote_name.text.strip()
            url = remote_url.text.strip()
            run_action("Adding remote", lambda: add_remote(root, name, url), after_change)

        def sync_remote(operation):
            remote = remote_picker.text.strip()
            username = remote_user.text.strip() or None
            token = remote_token.text or None
            if remote == "No remotes":
                self.show_message("No remote configured", "Add a remote URL first.")
                return
            if operation == "pull":
                action = lambda: pull_remote(root, remote, username, token)
            else:
                action = lambda: push_remote(root, remote, username, token)
            label = "Pull" if operation == "pull" else "Push"
            run_action(f"{label} {remote}", action, after_change)

        refresh_button.bind(on_release=refresh_data)
        init_button.bind(on_release=initialize)
        stage_button.bind(on_release=stage)
        unstage_button.bind(on_release=unstage)
        commit_button.bind(on_release=commit)
        create_branch_button.bind(on_release=create_new_branch)
        switch_branch_button.bind(on_release=switch_existing_branch)
        add_remote_button.bind(on_release=add_new_remote)
        pull_button.bind(on_release=lambda *_: sync_remote("pull"))
        push_button.bind(on_release=lambda *_: sync_remote("push"))
        close_button.bind(on_release=lambda *_: popup.dismiss())
        popup.open()
        refresh_data()

    def manage_interpreters(self, *_):
        if self.is_android:
            self.show_python_release_catalog()
            return

        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        panel.add_widget(_label("Installed Python interpreters", 13, _TEXT, True))
        interpreter_picker = Spinner(
            text="Scanning interpreters…",
            values=(),
            size_hint_y=None,
            height=dp(42),
            background_normal="",
            background_color=_PANEL_ALT,
            color=_TEXT,
        )
        path_label = _label("Interpreter path will appear here.", 11, _MUTED, height=dp(44))
        path_label.size_hint_y = None
        path_label.text_size = (Window.width * 0.72, None)
        status = _label("Detecting Python installations…", 11, _MUTED)
        panel.add_widget(interpreter_picker)
        panel.add_widget(path_label)
        panel.add_widget(status)

        controls = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        refresh = _button("Refresh", None, 90)
        use = _button("Use interpreter", None, 135, _ACCENT)
        cancel = _button("Close", None, 85)
        controls.add_widget(WidgetSpacer())
        controls.add_widget(_button("Release catalog", self.show_python_release_catalog, 120))
        controls.add_widget(refresh)
        controls.add_widget(cancel)
        controls.add_widget(use)
        panel.add_widget(controls)
        popup = self._popup("Python Interpreter", panel, (0.9, 0.58))
        items = []
        labels = []

        def update_path(*_):
            try:
                index = labels.index(interpreter_picker.text)
            except ValueError:
                path_label.text = "Select an installed interpreter."
                return
            path_label.text = items[index]["path"]

        interpreter_picker.bind(text=update_path)

        def complete_scan(found, error):
            refresh.disabled = False
            if error:
                status.text = f"Could not scan interpreters: {error}"
                status.color = _RED
                return
            items[:] = found
            labels[:] = [
                f'{item["label"]}  |  {item["path"]}'
                for item in found
            ]
            interpreter_picker.values = labels
            preferred = (
                self.project_metadata.get("interpreter")
                if self.current_project else self.selected_interpreter
            ) or sys.executable
            selected = next(
                (label for label, item in zip(labels, items) if item["path"] == preferred),
                labels[0] if labels else "",
            )
            interpreter_picker.text = selected or "No Python interpreter found"
            status.text = f"Found {len(found)} interpreter(s)."
            status.color = _MUTED
            update_path()

        def scan(*_):
            refresh.disabled = True
            status.text = "Scanning installed Python interpreters…"
            status.color = _MUTED

            def worker():
                try:
                    found = discover_interpreters()
                    Clock.schedule_once(lambda _dt: complete_scan(found, None), 0)
                except Exception as exc:
                    Clock.schedule_once(
                        lambda _dt, error=exc: complete_scan([], error), 0
                    )

            self._interpreter_scan_thread = threading.Thread(
                target=worker, daemon=True, name="PyForge-Interpreter-Scan"
            )
            self._interpreter_scan_thread.start()

        def choose(*_):
            try:
                index = labels.index(interpreter_picker.text)
                chosen = items[index]
            except (ValueError, IndexError):
                self.show_message("No interpreter selected", "Choose an available Python interpreter first.")
                return
            if self.current_project:
                metadata = dict(self.project_metadata)
                metadata["interpreter"] = chosen["path"]
                metadata.setdefault("environment", {
                    "enabled": False, "path": None, "status": "disabled",
                })
                manifest = self.project_manifest or (
                    self.current_project / f"{self.current_project.name}.forproj"
                )
                try:
                    write_project_manifest(manifest, metadata, overwrite=manifest.exists())
                except OSError as exc:
                    self.show_message("Could not save interpreter", str(exc))
                    return
                self.project_metadata = metadata
                self.project_manifest = manifest
                status_message = f"Project interpreter set to Python {chosen['version']}"
            else:
                self.selected_interpreter = chosen["path"]
                if self.settings_store is not None:
                    self.settings_store.put("python", path=chosen["path"])
                status_message = f"Default interpreter set to Python {chosen['version']}"
            popup.dismiss()
            self.set_status(status_message)

        refresh.bind(on_release=scan)
        use.bind(on_release=choose)
        cancel.bind(on_release=lambda *_: popup.dismiss())
        popup.open()
        scan()

    # ------------------------------------------------------------------
    # Dialog and status helpers
    # ------------------------------------------------------------------
    def _popup(self, title, content, size=(0.8, 0.55)):
        popup = ModalView(
            size_hint=size, auto_dismiss=False,
            background_color=(0.02, 0.025, 0.035, 0.98),
        )
        box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(8))
        box.add_widget(_label(title, 15, _TEXT, True, height=dp(30)))
        box.add_widget(content)
        popup.add_widget(box)
        return popup

    def show_message(self, title, message):
        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        body = Label(
            text=str(message), color=_TEXT, halign="left", valign="top",
            text_size=(Window.width * 0.72, None),
        )
        body.bind(texture_size=lambda obj, size: setattr(obj, "height", max(dp(50), size[1] + dp(12))))
        panel.add_widget(body)
        close = _button("Close", None, 90, _ACCENT)
        panel.add_widget(close)
        popup = self._popup(title, panel, (0.88, 0.48))
        close.bind(on_release=lambda *_: popup.dismiss())
        popup.open()

    def _confirm_dialog(self, title, message, on_save, on_discard):
        panel = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        panel.add_widget(_label(message, 13, _TEXT, height=dp(60)))
        buttons = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6))
        save = _button("Save", None, 90, _ACCENT)
        discard = _button("Discard", None, 95)
        cancel = _button("Cancel", None, 90)
        buttons.add_widget(WidgetSpacer())
        buttons.add_widget(cancel)
        buttons.add_widget(discard)
        buttons.add_widget(save)
        panel.add_widget(buttons)
        popup = self._popup(title, panel, (0.86, 0.36))
        save.bind(on_release=lambda *_: (popup.dismiss(), on_save()))
        discard.bind(on_release=lambda *_: (popup.dismiss(), on_discard()))
        cancel.bind(on_release=lambda *_: popup.dismiss())
        popup.open()

    def set_status(self, message, error=False):
        self.status_text.text = str(message)
        self.status_text.color = _RED if error else _MUTED

    def _on_keyboard(self, _window, key, _scancode, _codepoint, modifiers):
        ctrl = "ctrl" in modifiers
        shift = "shift" in modifiers
        if ctrl and shift and key == 115:  # Ctrl+Shift+S
            self.save_as()
            return True
        if ctrl and key == 115:  # Ctrl+S
            self.save_active()
            return True
        if ctrl and key == 111:  # Ctrl+O
            self.open_file_dialog()
            return True
        if ctrl and key == 110:
            self.new_file()
            return True
        if key == 286:  # F5
            self.run_active()
            return True
        return False

    def on_stop(self):
        if self.run_session:
            self.run_session.stop()
        if self.android_runner:
            self.android_runner.stop()
        for item in list(self.terminal_sessions):
            session = item.get("session")
            if session:
                session.close()
        for record in self.open_tabs:
            if record["dirty"]:
                # Kivy's shutdown callback cannot block on a modal. Leave the
                # source untouched on disk and warn via the standard logger.
                import logging
                logging.warning("Closing PyForge with unsaved changes in %s",
                                record["path"] or "Untitled.py")


class WidgetSpacer(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(size_hint=(1, 1), **kwargs)


def subprocess_quote(value):
    import shlex
    if os.name == "nt":
        import subprocess
        return subprocess.list2cmdline([str(value)])
    return shlex.quote(str(value))


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else None
    PyForgeApp(launch_target=target).run()
