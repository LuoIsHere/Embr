"""Record the pictures of the quick start guide from scripts/guide/scenes.html.

Each page's scene is opened in headless Microsoft Edge (Chrome DevTools Protocol over a
WebSocket, standard library only), its animations are paused and stepped frame by frame,
every frame is captured at twice the size with a transparent background, and the frames
are joined into an animated WebP that plays once (see the encoding section):

    src/embr/resources/guide/<page>-<theme>-<lang>.webp   (pages with text in the picture)
    src/embr/resources/guide/<page>-<theme>.webp          (NEUTRAL_PAGES)

Needs Edge (or Chrome: --browser) and PySide6 (its WebP writer); not part of the build.
Run it after changing scenes.html or the guide's pages:

    uv run python scripts/guide/record.py            # every picture
    uv run python scripts/guide/record.py --page 4   # one page, every theme and language
"""

import argparse
import base64
import contextlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections.abc import Generator
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QCoreApplication, QIODevice, QRect
from PySide6.QtGui import QImage, QImageWriter

REPO = Path(__file__).resolve().parents[2]
SCENES = Path(__file__).resolve().with_name("scenes.html")
OUT = REPO / "src" / "embr" / "resources" / "guide"
PAGES = 8
NEUTRAL_PAGES = (7,)
"""Pages whose picture holds no interface text: recorded once per theme."""
THEMES = ("light", "dark")
LANGS = ("en", "zh")
WIDTH, HEIGHT, SCALE = 760, 360, 2
"""The picture area of the dialog (embr.ui.dialogs.guide.HERO), captured at 2x."""
FPS = 24
TAIL_MS = 200
"""Recorded after the last animation ends, so the last frame is the settled scene."""
ATTEMPTS = 3  # browsers tried per picture
QUALITY = 82
"""Of the lossy colour (Qt's WebP writer)."""
ALPHA_STEP = 4
"""The alpha channel is rounded down to multiples of this (255 kept) before encoding. WebP
stores alpha losslessly, so soft shadows fading in cost most of a picture; 64 levels
instead of 256 make it about a fifth smaller without a visible change."""
EDGE = (
    Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    / "Microsoft/Edge/Application/msedge.exe",
)


def picture_name(page: int, theme: str, lang: str) -> str:
    """As embr.ui.dialogs.guide looks the picture up."""
    if page in NEUTRAL_PAGES:
        return f"{page}-{theme}.webp"
    return f"{page}-{theme}-{lang}.webp"


# ---- a minimal WebSocket client (RFC 6455, text frames, client side) ------------------


class WebSocket:
    def __init__(self, url: str) -> None:
        assert url.startswith("ws://")
        host_port, _, path = url[5:].partition("/")
        host, _, port = host_port.partition(":")
        self._sock = socket.create_connection((host, int(port)), timeout=20)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            f"GET /{path} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(request.encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise ConnectionError("the browser closed the connection")
            reply += chunk
        head, _, self._rest = reply.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError(head.decode(errors="replace"))

    def _read(self, size: int) -> bytes:
        while len(self._rest) < size:
            chunk = self._sock.recv(1 << 20)
            if not chunk:
                raise ConnectionError("the browser closed the connection")
            self._rest += chunk
        data, self._rest = self._rest[:size], self._rest[size:]
        return data

    def send(self, text: str) -> None:
        payload = text.encode()
        header = bytearray([0x81])
        if len(payload) < 126:
            header.append(0x80 | len(payload))
        elif len(payload) < 1 << 16:
            header += bytes([0x80 | 126]) + struct.pack(">H", len(payload))
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", len(payload))
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + mask + masked)

    def receive(self) -> str:
        message = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                (size,) = struct.unpack(">H", self._read(2))
            elif size == 127:
                (size,) = struct.unpack(">Q", self._read(8))
            payload = self._read(size)
            opcode = first & 0x0F
            if opcode == 0x8:
                raise ConnectionError("the browser closed the connection")
            if opcode in (0x9, 0xA):  # ping / pong: not used by the browser here
                continue
            message += payload
            if first & 0x80:
                return message.decode()

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._sock.close()


class Browser:
    """One page of headless Edge, driven through the DevTools Protocol."""

    def __init__(self, executable: Path) -> None:
        self._profile = Path(tempfile.mkdtemp(prefix="embr-guide-"))
        self._process = subprocess.Popen(
            [
                str(executable),
                "--headless=new",
                "--remote-debugging-port=0",
                f"--user-data-dir={self._profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--hide-scrollbars",
                "--force-color-profile=srgb",
                "--allow-file-access-from-files",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        port_file = self._profile / "DevToolsActivePort"
        deadline = time.monotonic() + 30
        while not port_file.is_file() or not port_file.read_text().strip():
            if time.monotonic() > deadline:
                raise TimeoutError("the browser did not start")
            time.sleep(0.1)
        port = port_file.read_text().split()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list") as answer:
            targets = json.load(answer)
        page = next(t for t in targets if t["type"] == "page")
        self._ws = WebSocket(page["webSocketDebuggerUrl"])
        self._next = 0

    def call(self, method: str, **params: Any) -> dict[str, Any]:
        self._next += 1
        ident = self._next
        self._ws.send(json.dumps({"id": ident, "method": method, "params": params}))
        while True:
            message = json.loads(self._ws.receive())
            if message.get("id") == ident:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})

    def evaluate(self, expression: str) -> Any:
        result = self.call(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        if "exceptionDetails" in result:
            raise RuntimeError(f"{expression}: {result['exceptionDetails']}")
        return result["result"].get("value")

    def close(self) -> None:
        self._ws.close()
        self._process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._process.wait(10)
        shutil.rmtree(self._profile, ignore_errors=True)


@contextlib.contextmanager
def browser(executable: Path) -> Generator[Browser]:
    started = Browser(executable)
    try:
        started.call(
            "Emulation.setDeviceMetricsOverride",
            width=WIDTH,
            height=HEIGHT,
            deviceScaleFactor=SCALE,
            mobile=False,
        )
        started.call(
            "Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0}
        )
        started.call("Page.enable")
        yield started
    finally:
        started.close()


# ---- encoding: an animated WebP built frame by frame --------------------------------------
#
# libwebp's own animation encoder (WebPAnimEncoder, as in ffmpeg's libwebp_anim) treats a
# pixel whose colour moved by less than a few steps since the previous frame as unchanged
# in lossy mode. A slow fade changes each pixel by less than that every frame, so it is
# never encoded and its first state stays on screen. Here each frame stores exactly the
# rectangle that changed (any difference), encoded from the captured frame and drawn
# without blending, so lossy errors never pile up.

ALPHA_TABLE = bytes(255 if v == 255 else v - v % ALPHA_STEP for v in range(256))


def pixels(png: bytes) -> bytes:
    """A captured frame as RGBA bytes (rows of WIDTH * SCALE * 4), alpha rounded down to
    ALPHA_STEP."""
    image = QImage.fromData(png).convertToFormat(QImage.Format.Format_RGBA8888)
    assert (image.width(), image.height()) == (WIDTH * SCALE, HEIGHT * SCALE)
    assert image.bytesPerLine() == image.width() * 4
    data = bytearray(image.constBits())
    data[3::4] = data[3::4].translate(ALPHA_TABLE)
    return bytes(data)


def changed_rect(before: bytes, after: bytes) -> tuple[int, int, int, int] | None:
    """(x, y, width, height) around every pixel that differs, x and y even (a frame's
    offset is stored halved); None when nothing changed."""
    width, height = WIDTH * SCALE, HEIGHT * SCALE
    stride = width * 4
    top = bottom = -1
    left, right = width, -1
    for y in range(height):
        old, new = before[y * stride : (y + 1) * stride], after[y * stride : (y + 1) * stride]
        if old == new:
            continue
        if top < 0:
            top = y
        bottom = y
        # the first and the last differing byte of the row, from the XOR of the two rows
        diff = int.from_bytes(old, "big") ^ int.from_bytes(new, "big")
        first = stride - 1 - (diff.bit_length() - 1) // 8
        last = stride - 1 - ((diff & -diff).bit_length() - 1) // 8
        left, right = min(left, first // 4), max(right, last // 4)
    if top < 0:
        return None
    left -= left % 2
    top -= top % 2
    return left, top, right - left + 1, bottom - top + 1


def _chunk(tag: bytes, payload: bytes) -> bytes:
    return tag + struct.pack("<I", len(payload)) + payload + b"\0" * (len(payload) % 2)


def _u24(value: int) -> bytes:
    return value.to_bytes(3, "little")


def encoded_rect(frame: bytes, rect: tuple[int, int, int, int]) -> bytes:
    """The ALPH / VP8 (or VP8L) chunks of `rect` of `frame` as a lossy still WebP."""
    width, height = WIDTH * SCALE, HEIGHT * SCALE
    image = QImage(frame, width, height, width * 4, QImage.Format.Format_RGBA8888).copy(
        QRect(*rect)
    )
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buffer, b"webp")
    writer.setQuality(QUALITY)
    if not writer.write(image):
        raise RuntimeError(f"Qt cannot write WebP: {writer.errorString()}")
    data = bytes(buffer.data().data())
    chunks = b""
    at = 12  # after "RIFF", the size and "WEBP"
    while at < len(data):
        tag, size = data[at : at + 4], struct.unpack("<I", data[at + 4 : at + 8])[0]
        if tag in (b"ALPH", b"VP8 ", b"VP8L"):
            chunks += data[at : at + 8 + size + size % 2]
        at += 8 + size + size % 2
    return chunks


def animated_webp(frames: list[tuple[tuple[int, int, int, int], bytes, int]]) -> bytes:
    """A WebP that plays (rect, chunks, milliseconds shown) once, each frame replacing its
    rectangle (no blending, nothing disposed), on a transparent canvas."""
    width, height = WIDTH * SCALE, HEIGHT * SCALE
    body = b"WEBP"
    body += _chunk(b"VP8X", bytes([0x10 | 0x02, 0, 0, 0]) + _u24(width - 1) + _u24(height - 1))
    body += _chunk(b"ANIM", struct.pack("<IH", 0, 1))  # transparent background, played once
    for (x, y, w, h), chunks, duration in frames:
        head = _u24(x // 2) + _u24(y // 2) + _u24(w - 1) + _u24(h - 1) + _u24(duration)
        body += _chunk(b"ANMF", head + bytes([0x02]) + chunks)  # 0x02: do not blend
    return b"RIFF" + struct.pack("<I", len(body)) + body


# ---- recording --------------------------------------------------------------------------


def record(page_browser: Browser, page: int, theme: str, lang: str, version: str) -> Path:
    url = SCENES.as_uri() + f"?page={page}&theme={theme}&lang={lang}&version={version}"
    page_browser.call("Page.navigate", url=url)
    deadline = time.monotonic() + 30
    while page_browser.evaluate("document.readyState") != "complete":
        if time.monotonic() > deadline:
            raise TimeoutError(url)
        time.sleep(0.05)
    end = float(page_browser.evaluate("window.prepare()")) + TAIL_MS
    count = int(end * FPS / 1000) + 1
    starts = [round(index * 1000 / FPS) for index in range(count + 1)]
    frames: list[tuple[tuple[int, int, int, int], bytes, int]] = []
    previous: bytes | None = None
    for index in range(count):
        page_browser.evaluate(f"window.seek({index * 1000 / FPS})")
        shot = page_browser.call("Page.captureScreenshot", format="png", fromSurface=True)
        frame = pixels(base64.b64decode(shot["data"]))
        shown = starts[index + 1] - starts[index]
        full = (0, 0, WIDTH * SCALE, HEIGHT * SCALE)
        rect = full if previous is None else changed_rect(previous, frame)
        if rect is None:  # the same picture: the previous frame stays longer
            last_rect, chunks, duration = frames[-1]
            frames[-1] = (last_rect, chunks, duration + shown)
        else:
            frames.append((rect, encoded_rect(frame, rect), shown))
        previous = frame
    target = OUT / picture_name(page, theme, lang)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(animated_webp(frames))
    return target


def _record_with_retry(executable: Path, *args: Any) -> Path:
    """`record` in a browser of its own. Headless Edge now and then stops answering a
    screenshot request after many navigations; a new browser then records the picture."""
    for attempt in range(ATTEMPTS):
        try:
            with browser(executable) as page_browser:
                return record(page_browser, *args)
        except TimeoutError:
            if attempt == ATTEMPTS - 1:
                raise
            print(f"  the browser stopped answering; trying again ({args[:3]})", flush=True)
    raise AssertionError("unreachable")


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the pictures of the quick start guide.")
    parser.add_argument("--page", type=int, choices=range(1, PAGES + 1), help="only this page")
    parser.add_argument("--browser", type=Path, help="Edge or Chrome (default: Edge)")
    options = parser.parse_args()
    executable = options.browser or next((p for p in EDGE if p.is_file()), None)
    if executable is None or not executable.is_file():
        parser.error("Microsoft Edge not found; name a browser with --browser")
    sys.path.insert(0, str(REPO / "src"))
    from embr import __version__

    _app = QCoreApplication.instance() or QCoreApplication([])  # loads the image plugins

    pages = [options.page] if options.page else range(1, PAGES + 1)
    total = 0
    for page in pages:
        for theme in THEMES:
            for lang in LANGS[:1] if page in NEUTRAL_PAGES else LANGS:
                started = time.monotonic()
                target = _record_with_retry(executable, page, theme, lang, __version__)
                size = target.stat().st_size
                total += size
                print(
                    f"{target.relative_to(REPO).as_posix()}  {size / 1024:.0f} KB  "
                    f"({time.monotonic() - started:.1f} s)",
                    flush=True,
                )
    print(f"{total / 1024:.0f} KB in all")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
