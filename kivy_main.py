"""Cross-platform Kivy frontend prototype for PyForge.

Run on desktop with: python kivy_main.py
Android packaging is configured separately through Buildozer.
"""

import os
import sys
from pathlib import Path

from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.textinput import TextInput

from Core.kivy_runtime import create_project, run_script


class PyForgeKivyApp(App):
    title = "PyForge"

    def build(self):
        self.current_project = None
        self.current_file = None
        self._build_ui()
        return self.root

    def _build_ui(self):
        root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
        header = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        header.add_widget(Label(text="[b]PyForge[/b]", markup=True, font_size="22sp", halign="left"))
        self.project_label = Label(text="No project open", shorten=True, halign="right")
        header.add_widget(self.project_label)
        root.add_widget(header)

        actions = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
        for title, callback in (
            ("New project", self.new_project),
            ("Open file", self.open_file),
            ("Save", self.save_file),
            ("Run", self.run_file),
        ):
            button = Button(text=title)
            button.bind(on_release=callback)
            actions.add_widget(button)
        root.add_widget(actions)

        self.editor = TextInput(
            text="# Welcome to PyForge\n# Create a project or open a Python file.\n",
            multiline=True,
            font_name="RobotoMono",
            font_size="15sp",
            size_hint_y=0.72,
            background_color=(0.09, 0.10, 0.13, 1),
            foreground_color=(0.90, 0.92, 0.96, 1),
            cursor_color=(0.4, 0.7, 1, 1),
        )
        root.add_widget(self.editor)

        self.output = TextInput(
            text="Output will appear here.",
            readonly=True,
            multiline=True,
            size_hint_y=0.28,
            font_size="13sp",
            background_color=(0.06, 0.07, 0.09, 1),
            foreground_color=(0.78, 0.83, 0.88, 1),
        )
        root.add_widget(self.output)
        self.root = root

    def _message(self, message):
        self.output.text = str(message)

    def new_project(self, *_):
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        name = TextInput(hint_text="Project name", multiline=False, size_hint_y=None, height=dp(44))
        location = TextInput(
            text=str(Path(self.user_data_dir) / "projects") if self.is_android else str(Path.home() / "PyForgeProjects"),
            multiline=False, size_hint_y=None, height=dp(44),
        )
        create = Button(text="Create", size_hint_y=None, height=dp(46))
        content.add_widget(Label(text="Project name"))
        content.add_widget(name)
        content.add_widget(Label(text="Parent folder"))
        content.add_widget(location)
        content.add_widget(create)
        popup = ModalView(size_hint=(0.92, 0.62))
        popup.add_widget(content)

        def submit(*_):
            try:
                project = create_project(location.text, name.text)
                self.current_project = project
                self.current_file = project / "main.py"
                self.editor.text = self.current_file.read_text(encoding="utf-8")
                self.project_label.text = project.name
                self._message(f"Created project: {project}")
                popup.dismiss()
            except Exception as exc:
                self._message(f"Project creation failed: {exc}")

        create.bind(on_release=submit)
        popup.open()

    @property
    def is_android(self):
        return "ANDROID_ARGUMENT" in os.environ or sys.platform == "android"

    def open_file(self, *_):
        start = str(self.current_project or Path(self.user_data_dir if self.is_android else Path.home()))
        chooser = FileChooserListView(path=start, filters=["*.py", "*.txt", "*.md"])
        popup = ModalView(size_hint=(0.96, 0.92))
        panel = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(8))
        panel.add_widget(chooser)
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
        select = Button(text="Open")
        cancel = Button(text="Cancel")
        buttons.add_widget(select)
        buttons.add_widget(cancel)
        panel.add_widget(buttons)
        popup.add_widget(panel)

        def choose(*_):
            if chooser.selection:
                path = Path(chooser.selection[0])
                try:
                    self.editor.text = path.read_text(encoding="utf-8")
                    self.current_file = path
                    self.current_project = path.parent
                    self.project_label.text = path.parent.name
                    self._message(f"Opened {path}")
                    popup.dismiss()
                except (OSError, UnicodeError) as exc:
                    self._message(f"Could not open file: {exc}")

        select.bind(on_release=choose)
        cancel.bind(on_release=lambda *_: popup.dismiss())
        popup.open()

    def save_file(self, *_):
        if self.current_file is None:
            self._message("Create a project or open a file first.")
            return
        try:
            self.current_file.parent.mkdir(parents=True, exist_ok=True)
            self.current_file.write_text(self.editor.text, encoding="utf-8")
            self._message(f"Saved {self.current_file}")
        except OSError as exc:
            self._message(f"Save failed: {exc}")

    def run_file(self, *_):
        if self.current_file is None:
            self._message("Create a project or open a file first.")
            return
        self.save_file()
        try:
            output, code = run_script(self.current_file)
            self._message(f"Exit code: {code}\n\n{output}")
        except Exception as exc:
            self._message(f"Run failed: {exc}")


if __name__ == "__main__":
    PyForgeKivyApp().run()
