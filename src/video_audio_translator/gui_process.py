"""Threaded CLI execution, merged output, optional exclusive log and cancellation."""

import codecs
import json
import os
import queue
import signal
import subprocess
import threading


class CommandProcess:
    def __init__(self, argv, cwd, log_path=None, *, history_path=None, interactive=False):
        self.argv, self.cwd, self.log_path = list(argv), cwd, log_path
        self.history_path = history_path
        self.interactive = interactive
        self._pending_output = ""
        self.events = queue.Queue(maxsize=2048)
        self.process = None
        self.stopping = threading.Event()
        self.finished = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="translator-cli").start()

    def respond(self, value):
        """Send one answer; None means the dialog was cancelled (EOF)."""
        try:
            self.process.stdin.write((json.dumps(value) + "\n").encode("utf-8"))
            self.process.stdin.flush()
        except (AttributeError, OSError, ValueError):
            pass  # The command may have been stopped while its dialog was open.

    def _emit_output(self, output, *, final=False):
        from .interaction import PROMPT_PREFIX
        if not self.interactive:
            if output:
                self.events.put(("output", output))
            return
        self._pending_output += output
        while "\n" in self._pending_output:
            line, self._pending_output = self._pending_output.split("\n", 1)
            if line.startswith(PROMPT_PREFIX):
                self.events.put(("prompt", json.loads(line[len(PROMPT_PREFIX):])))
            else:
                self.events.put(("output", line + "\n"))
        if final and self._pending_output:
            self.events.put(("output", self._pending_output))
            self._pending_output = ""

    def stop(self):
        self.stopping.set()
        threading.Thread(target=self._stop, daemon=True, name="translator-stop").start()

    def _stop(self):
        process = self.process
        if process is None or process.poll() is not None:
            return
        try:
            if os.name == "nt":
                # Kill the process tree, including dependency-setup restart children.
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, check=False)
            else:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass

    def _run(self):
        log = None
        try:
            if self.log_path:
                # Never truncate a source, prior log, or artifact selected by mistake.
                log = open(self.log_path, "x", encoding="utf-8", newline="")
            environment = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            from .interaction import GUI_INPUT_ENV
            environment.pop(GUI_INPUT_ENV, None)
            if self.interactive:
                environment[GUI_INPUT_ENV] = "1"
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
            self.process = subprocess.Popen(self.argv, cwd=self.cwd, env=environment,
                                            stdin=subprocess.PIPE if self.interactive else subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
            if self.history_path is not None:
                from .gui_history import record_call
                try:
                    record_call(self.argv, self.cwd, self.history_path)
                except OSError as error:
                    self.events.put(("output", f"Warning: could not save command history: {error}\n"))
            if self.stopping.is_set():
                self._stop()
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            with self.process.stdout as stream:
                while chunk := stream.read1(4096):
                    output = decoder.decode(chunk)
                    if log:
                        log.write(output)
                        log.flush()
                    self._emit_output(output)
                tail = decoder.decode(b"", final=True)
                if tail:
                    if log:
                        log.write(tail)
                self._emit_output(tail, final=True)
            code = self.process.wait()
            self.events.put(("exit", code))
        except Exception as error:
            if self.process is not None and self.process.poll() is None:
                self._stop()
                self.process.wait()
            self.events.put(("error", str(error)))
        finally:
            if self.process is not None and self.process.stdin is not None:
                self.process.stdin.close()
            if log:
                log.close()
            self.finished.set()
