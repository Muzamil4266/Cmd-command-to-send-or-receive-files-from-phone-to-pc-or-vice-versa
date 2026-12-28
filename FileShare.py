import html
import os
import re
import socket
import threading
import time
import tkinter as tk
import urllib.parse as u
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tkinter import filedialog

BASE_DIR = "C:/Users/khano" if os.path.exists("C:/Users/khano") else os.path.expanduser("~")
PORT = 8000
CHUNK = 256 * 1024
PRINT_LOCK = threading.Lock()


def get_active_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 80))
        return s.getsockname()[0]
    except Exception:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


def disable_quick_edit():
    """Stop a mouse click in cmd from freezing output and the transfer."""
    if os.name != "nt":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.GetStdHandle(-10)
    mode = ctypes.c_uint32()
    if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        kernel32.SetConsoleMode(handle, (mode.value & ~0x40) | 0x80)


class Progress:
    active = None

    def __init__(self, label, tot):
        self.label = label
        self.tot = tot
        self.cur = 0
        self.start = self.last = time.perf_counter()
        self.show()

    def add(self, n):
        self.cur += n
        if time.perf_counter() - self.last >= 0.2:
            self.show()

    def show(self, status=""):
        self.last = time.perf_counter()
        pct = min(100.0, self.cur * 100.0 / self.tot) if self.tot else 100.0
        filled = int(pct / 5)
        bar = "#" * filled + "-" * (20 - filled)
        speed = self.cur / max(self.last - self.start, 0.001) / 1048576
        line = f"{self.label} [{bar}] {pct:3.0f}% {self.cur/1048576:.1f}/{self.tot/1048576:.1f}MB {speed:.1f}MB/s {status}"
        with PRINT_LOCK:
            if Progress.active not in (None, self):
                print()
            Progress.active = self
            print(f"\r{line:<78}", end="", flush=True)

    def finish(self, status):
        self.show(status)
        with PRINT_LOCK:
            print(flush=True)
            Progress.active = None


def safe_name(raw):
    name = os.path.basename(raw.replace("\\", "/"))
    return re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")


def receive_files(stream, length, boundary, save_dir, progress):
    """Stream multipart upload straight to disk. Returns saved file names."""
    delim = b"\r\n--" + boundary
    buf = bytearray(b"\r\n")
    left = length

    def fill():
        nonlocal left
        data = stream.read1(min(CHUNK, left)) if left > 0 else b""
        if not data:
            raise ConnectionError("upload stopped early")
        left -= len(data)
        buf.extend(data)
        progress.add(len(data))

    def read_until(marker, out=None):
        while True:
            i = buf.find(marker)
            if i >= 0:
                if out:
                    out.write(buf[:i])
                head = bytes(buf[:i]) if not out else b""
                del buf[: i + len(marker)]
                return head
            safe = len(buf) - len(marker) + 1
            if safe > 0:
                if out:
                    out.write(buf[:safe])
                del buf[:safe]
            fill()

    saved = []
    read_until(delim)
    while True:
        while len(buf) < 2:
            fill()
        if buf[:2] == b"--":
            break
        while b"\r\n\r\n" not in buf:
            fill()
            if b"\r\n\r\n" not in buf and len(buf) > 65536:
                raise ValueError("bad upload header")
        header = read_until(b"\r\n\r\n").decode("utf-8", "ignore")
        match = re.search(r'filename="([^"]*)"', header)
        name = safe_name(match.group(1)) if match else ""
        if not name:
            read_until(delim)
            continue
        final = os.path.join(save_dir, name)
        temp = final + ".part"
        try:
            with open(temp, "wb") as f:
                read_until(delim, f)
            os.replace(temp, final)
        finally:
            if os.path.exists(temp):
                os.remove(temp)
        saved.append(name)

    while left > 0:
        fill()
    return saved


def main():
    disable_quick_edit()
    print("\nFile Share v4")
    print("1. Send files from PC to phone")
    print("2. Receive files from phone to PC")
    choice = input("Choose (1 or 2): ").strip()

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", 1)

    files_map = {}
    save_dir = ""

    if choice == "1":
        selected = filedialog.askopenfilenames(title="Select files to send to phone")
        root.destroy()
        files_map = {os.path.basename(p): p for p in selected}
        if not files_map:
            return
    elif choice == "2":
        save_dir = filedialog.askdirectory(title="Select folder to save files", initialdir=BASE_DIR)
        root.destroy()
        if not save_dir:
            return
    else:
        root.destroy()
        print("Invalid choice.")
        return

    ip = get_active_ip()
    print(f"\nHere is the address http://{ip}:{PORT} open this on your phone in any browser like Chrome\n")
    print("Press Ctrl+C to stop when finished.\n")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_page(self, body, head_only=False):
            data = ('<meta name="viewport" content="width=device-width">' + body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if not head_only:
                self.wfile.write(data)

        def note(self, text):
            with PRINT_LOCK:
                if Progress.active:
                    print()
                    Progress.active = None
                print(f"[{time.strftime('%H:%M:%S')}] {self.client_address[0]} {text}", flush=True)

        def do_HEAD(self):
            self.do_GET(head_only=True)

        def do_GET(self, head_only=False):
            self.note(f"{self.command} {u.unquote(self.path)}")
            if choice != "1":
                self.send_page(
                    "<h3>Send Files to PC:</h3>"
                    '<form method="post" enctype="multipart/form-data">'
                    '<input type="file" name="f" multiple style="font-size:18px;margin:15px 0"><br>'
                    '<button style="font-size:20px;padding:10px 24px">Upload</button>'
                    "</form>",
                    head_only,
                )
                return
            if self.path == "/":
                links = "".join(
                    f'<a href="/d/{u.quote(name)}" download="{html.escape(name)}" '
                    f'style="font-size:20px;display:block;margin:12px 0">Download {html.escape(name)}</a>'
                    for name in files_map
                )
                self.send_page(f"<h3>PC Files:</h3>{links}", head_only)
                return
            key = u.unquote(self.path[3:])
            if key not in files_map:
                self.send_error(404)
                return
            path = files_map[key]
            tot = os.path.getsize(path)
            ascii_name = key.encode("ascii", "replace").decode().replace('"', "_")
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{u.quote(key)}",
            )
            self.send_header("Content-Length", str(tot))
            self.end_headers()
            if head_only:
                return
            progress = Progress(f"Send {key[:14]}", tot)
            view = memoryview(bytearray(CHUNK))
            status = "STOPPED"
            try:
                with open(path, "rb", buffering=0) as f:
                    while True:
                        n = f.readinto(view)
                        if not n:
                            break
                        self.connection.sendall(view[:n])
                        progress.add(n)
                status = "DONE"
            finally:
                progress.finish(status)

        def do_POST(self):
            match = re.search(r'boundary="?([^";]+)', self.headers.get("Content-Type", ""))
            if choice != "2" or not match:
                self.send_error(400)
                return
            tot = int(self.headers.get("Content-Length", 0))
            self.note("upload started")
            progress = Progress("Receive", tot)
            try:
                saved = receive_files(self.rfile, tot, match.group(1).encode(), save_dir, progress)
            except (OSError, ValueError) as e:
                progress.finish("FAILED")
                print(f"Upload failed: {e}")
                return
            progress.finish("DONE")
            for name in saved:
                print(f"Saved: {name}")
            self.send_page(
                f"<h3>Uploaded {len(saved)} file(s) to PC!</h3>"
                '<a href="/" style="font-size:18px">Upload more</a>'
            )

    class QuietServer(ThreadingHTTPServer):
        # On Windows, address reuse lets two copies share one port and split requests.
        allow_reuse_address = os.name != "nt"

        def handle_error(self, request, client_address):
            print("\nConnection dropped.")

    try:
        server = QuietServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is busy: an old copy is still running. Close it, then run again.")
        return
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
