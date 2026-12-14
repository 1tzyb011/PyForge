"""Cross-platform process sessions for PyForge's integrated terminal and runner.

Desktop terminal sessions use a real pseudo-terminal on POSIX systems. Windows
uses a persistent command process with redirected pipes. Android intentionally
does not pretend that an APK has access to a general-purpose OS shell.
"""
from __future__ import annotations

import builtins
import os
import queue
import signal
import subprocess
import sys
import threading
import traceback
from pathlib import Path


class TerminalUnavailable(RuntimeError):
    """Raised when the current platform cannot provide an OS shell."""


class TerminalSession:
    """One persistent interactive shell session.

    POSIX platforms use a PTY. Windows uses pywinpty and the native ConPTY
    backend when available, with a redirected-shell fallback for constrained
    installations.
    """

    def __init__(self, cwd, on_output, on_exit=None, rows=32, columns=110):
        self.cwd = str(Path(cwd).expanduser().resolve())
        self.on_output = on_output
        self.on_exit = on_exit or (lambda code: None)
        self.rows = max(8, int(rows))
        self.columns = max(30, int(columns))
        self.process = None
        self.master_fd = None
        self._reader = None
        self._closed = False
        self._lock = threading.RLock()
        self._windows_pipe = False
        self._windows_pty = False
        self._winpty = None

    @staticmethod
    def available():
        return "ANDROID_ARGUMENT" not in os.environ and sys.platform != "android"

    def start(self):
        if not self.available():
            raise TerminalUnavailable(
                "An operating-system shell is not exposed to Android apps. "
                "Use the Python Run console on this device."
            )
        Path(self.cwd).mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            self._start_windows()
        else:
            self._start_posix()
        return self

    def _start_posix(self):
        import fcntl
        import pty
        import struct
        import termios

        master, slave = pty.openpty()
        self.master_fd = master
        fcntl.ioctl(slave, termios.TIOCSWINSZ,
                    struct.pack("HHHH", self.rows, self.columns, 0, 0))
        shell = os.environ.get("SHELL") or (
            "/bin/bash" if Path("/bin/bash").exists() else "/bin/sh"
        )
        shell_name = Path(shell).name.lower()
        if shell_name in {"bash", "bash.exe"}:
            args = [shell, "-i"]
        elif shell_name in {"zsh", "zsh.exe"}:
            args = [shell, "-i"]
        else:
            args = [shell, "-i"]

        env = os.environ.copy()
        env.update({"TERM": "xterm-256color", "COLUMNS": str(self.columns),
                    "LINES": str(self.rows), "PYTHONUNBUFFERED": "1"})

        def attach_controlling_terminal():
            # start_new_session creates a session leader; attach fd 0 as its
            # controlling terminal after subprocess has duplicated the PTY.
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        try:
            self.process = subprocess.Popen(
                args, cwd=self.cwd, env=env,
                stdin=slave, stdout=slave, stderr=slave,
                close_fds=True, start_new_session=True,
                preexec_fn=attach_controlling_terminal,
            )
        except Exception:
            os.close(master)
            self.master_fd = None
            raise
        finally:
            os.close(slave)

        self._reader = threading.Thread(
            target=self._read_posix, name="PyForge-PTY", daemon=True
        )
        self._reader.start()

    def _start_windows(self):
        candidates = []
        if os.environ.get("PYFORGE_TERMINAL"):
            candidates.append(os.environ["PYFORGE_TERMINAL"])
        powershell = shutil_which("pwsh") or shutil_which("powershell")
        if powershell:
            candidates.append(powershell)
        candidates.append(os.environ.get("COMSPEC", "cmd.exe"))
        command = candidates[0]
        name = Path(command).name.lower()
        args = [command, "-NoLogo"] if "powershell" in name or name == "pwsh" else [command]

        env = os.environ.copy()
        env.update({"TERM": "xterm-256color", "COLUMNS": str(self.columns),
                    "LINES": str(self.rows), "PYTHONUNBUFFERED": "1"})
        try:
            from winpty import PtyProcess
            self._winpty = PtyProcess.spawn(
                args, cwd=self.cwd, env=env,
                dimensions=(self.rows, self.columns),
            )
            self._windows_pty = True
            self._reader = threading.Thread(
                target=self._read_windows_pty,
                name="PyForge-ConPTY",
                daemon=True,
            )
            self._reader.start()
            return
        except Exception as exc:
            # A basic persistent shell remains available if ConPTY is
            # unavailable in a custom or older Windows environment.
            self._winpty = None
            self._windows_pty_error = str(exc)

        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self.process = subprocess.Popen(
            args, cwd=self.cwd, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            bufsize=0, creationflags=creationflags,
        )
        self._windows_pipe = True
        self._reader = threading.Thread(
            target=self._read_windows, name="PyForge-Terminal", daemon=True
        )
        self._reader.start()

    def _read_posix(self):
        import errno
        while not self._closed and self.master_fd is not None:
            try:
                data = os.read(self.master_fd, 4096)
                if not data:
                    break
                self.on_output(data.decode("utf-8", errors="replace"))
            except OSError as exc:
                if exc.errno not in (errno.EIO, errno.EBADF):
                    self.on_output(f"\n[terminal read error: {exc}]\n")
                break
        code = self.process.wait() if self.process else None
        self.on_exit(code)

    def _read_windows_pty(self):
        process = self._winpty
        if process is None:
            return
        try:
            while not self._closed:
                try:
                    data = process.read(4096)
                except EOFError:
                    break
                if not data:
                    if not process.isalive():
                        break
                    continue
                self.on_output(data)
        except (OSError, ValueError):
            pass
        self.on_exit(process.exitstatus)

    def _read_windows(self):
        try:
            while not self._closed and self.process and self.process.stdout:
                data = self.process.stdout.read(4096)
                if not data:
                    break
                self.on_output(data.decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            pass
        code = self.process.wait() if self.process else None
        self.on_exit(code)

    def write(self, value):
        if self._windows_pty:
            if not self._winpty or not self._winpty.isalive():
                raise TerminalUnavailable("This terminal session has exited.")
            normalized = str(value).replace("\r\n", "\n").replace("\n", "\r\n")
            with self._lock:
                self._winpty.write(normalized)
            return
        if not self.process or self.process.poll() is not None:
            raise TerminalUnavailable("This terminal session has exited.")
        payload = value.encode("utf-8", errors="replace")
        with self._lock:
            if self._windows_pipe:
                if self.process.stdin is None:
                    raise TerminalUnavailable("Terminal input is unavailable.")
                payload = str(value).replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8", errors="replace")
                self.process.stdin.write(payload)
                self.process.stdin.flush()
            else:
                os.write(self.master_fd, payload)

    def resize(self, rows, columns):
        self.rows, self.columns = max(8, int(rows)), max(30, int(columns))
        if self._windows_pty and self._winpty:
            try:
                self._winpty.setwinsize(self.rows, self.columns)
            except Exception:
                pass
            return
        if self.master_fd is None or os.name == "nt":
            return
        import fcntl
        import struct
        import termios
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ,
                    struct.pack("HHHH", self.rows, self.columns, 0, 0))
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGWINCH)
            except (ProcessLookupError, PermissionError):
                pass

    def interrupt(self):
        if self._windows_pty and self._winpty:
            try:
                if self._winpty.isalive():
                    self._winpty.sendintr()
            except (OSError, EOFError):
                pass
            return
        if not self.process or self.process.poll() is not None:
            return
        try:
            if self._windows_pipe:
                self.process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
            else:
                # The PTY's line discipline turns Ctrl-C into SIGINT for the
                # foreground process group, not merely the shell process.
                os.write(self.master_fd, b"\x03")
        except (OSError, ProcessLookupError):
            pass

    def close(self):
        self._closed = True
        if self._windows_pty and self._winpty:
            try:
                self._winpty.close(force=True)
            except Exception:
                pass
            self._winpty = None
            return
        process = self.process
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    process.terminate()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=1.5)
            except Exception:
                try:
                    if os.name == "nt":
                        process.kill()
                    else:
                        os.killpg(process.pid, signal.SIGKILL)
                except (OSError, ProcessLookupError):
                    pass
        if self.master_fd is not None:
            try:
                os.close(self.master_fd)
            except OSError:
                pass
            self.master_fd = None


def shutil_which(command):
    import shutil
    return shutil.which(command)


class PythonProcess:
    """Asynchronous Python process with streaming stdout, stderr and stdin."""

    def __init__(self, interpreter, script, cwd, on_output, on_exit=None):
        self.interpreter = str(interpreter)
        self.script = str(Path(script).resolve())
        self.cwd = str(Path(cwd).resolve())
        self.on_output = on_output
        self.on_exit = on_exit or (lambda code: None)
        self.process = None
        self._threads = []

    def start(self):
        if "ANDROID_ARGUMENT" in os.environ or sys.platform == "android":
            raise RuntimeError("Desktop subprocess execution is unavailable on Android.")
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
        self.process = subprocess.Popen(
            [self.interpreter, "-u", self.script], cwd=self.cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0, **kwargs,
        )
        for stream, is_error in ((self.process.stdout, False), (self.process.stderr, True)):
            thread = threading.Thread(
                target=self._read_stream, args=(stream, is_error),
                daemon=True, name="PyForge-Run-Output",
            )
            thread.start()
            self._threads.append(thread)
        threading.Thread(target=self._wait, daemon=True, name="PyForge-Run-Wait").start()
        return self

    def _read_stream(self, stream, is_error):
        try:
            while True:
                data = stream.read(4096)
                if not data:
                    break
                self.on_output(data.decode("utf-8", errors="replace"), is_error)
        except (OSError, ValueError):
            pass

    def _wait(self):
        code = self.process.wait() if self.process else -1
        for thread in self._threads:
            thread.join(timeout=2)
        self.on_exit(code)

    def send_input(self, value):
        if not self.process or self.process.poll() is not None or not self.process.stdin:
            return False
        try:
            self.process.stdin.write((value + "\n").encode("utf-8"))
            self.process.stdin.flush()
            return True
        except (OSError, BrokenPipeError):
            return False

    def stop(self):
        if not self.process or self.process.poll() is not None:
            return
        try:
            if os.name == "nt":
                self.process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
            else:
                os.killpg(self.process.pid, signal.SIGTERM)
            self.process.wait(timeout=1.5)
        except Exception:
            try:
                self.process.kill()
            except OSError:
                pass


class AndroidScriptRunner:
    """In-process Android runner that keeps execution off the Kivy UI thread.

    This is not a sandbox and cannot provide a hard process kill. It redirects
    normal print()/input() calls for this script and checks cancellation at
    Python line boundaries. Code importing sys and writing directly to
    sys.stdout may bypass the captured output.
    """

    def __init__(self, script, on_output, on_exit):
        self.script = Path(script).resolve()
        self.on_output = on_output
        self.on_exit = on_exit
        self.cancel_event = threading.Event()
        self.input_queue = queue.Queue()
        self.thread = None

    def start(self):
        if self.thread and self.thread.is_alive():
            raise RuntimeError("A script is already running.")
        self.thread = threading.Thread(target=self._run, daemon=True, name="PyForge-Android-Run")
        self.thread.start()
        return self

    def send_input(self, value):
        self.input_queue.put(value)

    def stop(self):
        self.cancel_event.set()
        self.input_queue.put(None)

    def _run(self):
        output = self.on_output
        old_cwd = os.getcwd()
        old_argv = sys.argv[:]
        script_parent = str(self.script.parent)
        inserted_path = script_parent not in sys.path
        try:
            source = self.script.read_text(encoding="utf-8")
            if inserted_path:
                sys.path.insert(0, script_parent)
            sys.argv = [str(self.script)]
            os.chdir(script_parent)

            def print_to_console(*values, sep=" ", end="\n", **_kwargs):
                output(sep.join(str(value) for value in values) + end, False)

            def console_input(prompt=""):
                if prompt:
                    output(str(prompt), False)
                value = self.input_queue.get()
                if value is None:
                    raise KeyboardInterrupt("Execution cancelled")
                return value

            namespace = {
                "__name__": "__main__",
                "__file__": str(self.script),
                "__package__": None,
                "__builtins__": dict(vars(builtins), print=print_to_console, input=console_input),
            }

            def cancellation_trace(_frame, _event, _arg):
                if self.cancel_event.is_set():
                    raise KeyboardInterrupt("Execution cancelled")
                return cancellation_trace

            sys.settrace(cancellation_trace)
            exec(compile(source, str(self.script), "exec"), namespace, namespace)
            code = 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 0
        except KeyboardInterrupt:
            output("\nExecution interrupted.\n", True)
            code = 130
        except BaseException:
            output(traceback.format_exc(), True)
            code = 1
        finally:
            sys.settrace(None)
            os.chdir(old_cwd)
            sys.argv = old_argv
            if inserted_path:
                try:
                    sys.path.remove(script_parent)
                except ValueError:
                    pass
            self.on_exit(code)
