"""Unpack the file you ship into an empty folder and start it there, as a stranger's computer would."""
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PRINTED = re.compile(r"(https?://(?:127\.0\.0\.1|localhost|\[::1\]):\d+)(/[^\s'\"<>]*)?")
NOWHERE = "http://127.0.0.1:9"
WINDOWS = os.name == "nt"


class Infra(Exception):
    """The walk could not be done. Says nothing about the product."""


class Broken(Exception):
    """The product did not do what its user needs."""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Product:
    """with Product(source, start) as p: p.url answers. source is a .zip, .tar.*, .tgz or a folder; start may use {port} and {python}.
    printed: the product chooses its own port and prints its address; p.page is then the page it named. stop: a command that ends what it keeps running."""

    def __init__(self, source, start, ready="/", wait=60, network=False, env=None, printed=False, stop=None):
        self.source, self.start, self.ready, self.wait, self.network, self.env, self.printed, self.stop = Path(source), start, ready, wait, network, env or {}, printed, stop
        self.port, self.process, self.seconds = free_port(), None, None
        self.url, self.page = None if printed else f"http://127.0.0.1:{self.port}", None

    def __enter__(self):
        self.room = Path(tempfile.mkdtemp(prefix="productwalk-"))
        try:
            self._unpack()
            self._launch()
        except BaseException:
            self.__exit__()
            raise
        return self

    def _unpack(self):
        self.app = self.room / "app"
        if self.source.is_dir():
            shutil.copytree(self.source, self.app, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
        elif self.source.is_file():
            try:
                shutil.unpack_archive(self.source, self.app, **({"filter": "data"} if self.source.suffix != ".zip" and hasattr(__import__("tarfile"), "data_filter") else {}))
            except (shutil.ReadError, ValueError, EOFError, OSError) as error:
                raise Broken(f"{self.source.name} does not unpack: {error}")
        else:
            raise Infra(f"no such file or folder: {self.source}")
        inside = list(self.app.iterdir())
        if len(inside) == 1 and inside[0].is_dir():  # the usual single folder at the top
            self.app = inside[0]

    def _launch(self):
        home = self.room / "home"
        home.mkdir()
        keep = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR", "TEMP", "TMP", "TMPDIR")
        env = {k: v for k, v in os.environ.items() if k.upper() in keep}  # your own settings and keys do not come along
        env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home), PORT=str(self.port), PYTHONDONTWRITEBYTECODE="1")
        if not self.network:
            env.update({k: NOWHERE for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}, NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        env.update(self.env)
        self.around = env
        self.log = self.room / "product.log"
        began = time.monotonic()
        with open(self.log, "wb") as out:
            self.process = subprocess.Popen(self.start.replace("{port}", str(self.port)).replace("{python}", f'"{sys.executable}"'), shell=True, cwd=self.app, env=env,
                                            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() - began < self.wait:
            if self.printed and not self.url:
                said = PRINTED.search(self.log.read_text("utf-8", "replace"))
                self.url, self.page = (said[1], said[2] or "/") if said else (None, None)
            try:
                if not self.url:
                    raise OSError("no address yet")
                direct.open(self.url + self.ready, timeout=5).close()
                self.seconds = round(time.monotonic() - began, 1)
                return
            except urllib.error.HTTPError as error:
                if error.code < 500:
                    self.seconds = round(time.monotonic() - began, 1)
                    return
            except OSError:
                pass
            if self.process.poll() is not None and not (self.printed and self.url):
                raise Broken(f"stopped by itself with exit code {self.process.returncode} before it answered. Last words: {self.last_words()}")
            time.sleep(0.1)
        raise Broken(f"{'printed no address' if self.printed and not self.url else f'no answer at {self.ready}'} within {self.wait} s. Last words: {self.last_words()}")

    def last_words(self):
        return " / ".join(self.log.read_text("utf-8", "replace").strip().splitlines()[-3:])[-400:] or "none"

    def __exit__(self, *_):
        if self.process and self.stop:
            try:
                subprocess.run(self.stop.replace("{python}", f'"{sys.executable}"'), shell=True, cwd=self.app, env=self.around, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
            except subprocess.TimeoutExpired:
                pass
        if self.process:
            if WINDOWS:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], capture_output=True)
            else:
                for sign in (signal.SIGTERM, signal.SIGKILL):  # the whole group, so nothing the product started stays behind
                    try:
                        os.killpg(self.process.pid, sign)
                        self.process.wait(5)
                    except (ProcessLookupError, PermissionError):
                        break
                    except subprocess.TimeoutExpired:
                        continue
            self.process.wait(10)
        shutil.rmtree(self.room, ignore_errors=True)
