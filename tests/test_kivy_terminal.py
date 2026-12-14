import os
import sys
import threading
from pathlib import Path

import pytest

from Core.kivy_terminal import PythonProcess, TerminalSession


def test_python_process_streams_output_and_accepts_stdin(tmp_path):
    script = tmp_path / "interactive.py"
    script.write_text(
        'print("READY", flush=True)\n'
        'value = input("NAME? ")\n'
        'print("GOT:" + value, flush=True)\n',
        encoding="utf-8",
    )
    output = []
    lock = threading.Lock()
    prompt_seen = threading.Event()
    exited = threading.Event()
    exit_code = []

    def on_output(value, _is_error=False):
        with lock:
            output.append(value)
            if "NAME?" in "".join(output):
                prompt_seen.set()

    def on_exit(code):
        exit_code.append(code)
        exited.set()

    process = PythonProcess(
        sys.executable, script, tmp_path, on_output, on_exit
    ).start()

    assert prompt_seen.wait(10), "Python process did not reach input()"
    assert process.send_input("PyForge")
    assert exited.wait(10), "Python process did not exit"
    with lock:
        combined = "".join(output)

    assert exit_code == [0]
    assert "READY" in combined
    assert "GOT:PyForge" in combined


@pytest.mark.skipif(os.name == "nt", reason="The Windows pipe backend is not a ConPTY terminal.")
def test_posix_terminal_keeps_a_persistent_pty_shell(tmp_path):
    output = []
    marker_seen = threading.Event()

    def on_output(value):
        output.append(value)
        if "PYFORGE_PTY_OK" in "".join(output):
            marker_seen.set()

    session = TerminalSession(tmp_path, on_output).start()
    try:
        session.write("printf 'PYFORGE_PTY_OK\\n'\n")
        assert marker_seen.wait(8), "PTY shell did not return command output"
    finally:
        session.close()


def test_python_process_stop_terminates_child(tmp_path):
    script = tmp_path / "wait_forever.py"
    script.write_text(
        "import time\n"
        "while True:\n"
        "    time.sleep(0.1)\n",
        encoding="utf-8",
    )
    exited = threading.Event()
    process = PythonProcess(
        sys.executable, script, tmp_path, lambda *_: None,
        lambda _code: exited.set(),
    ).start()

    process.stop()
    assert exited.wait(5)
