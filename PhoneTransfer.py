import datetime
import os
import socket
import ssl
import subprocess
import sys
import time
import tkinter as tk
import urllib.parse as u
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tkinter import filedialog

BASE_DIR = "C:/Users/khano" if os.path.exists("C:/Users/khano") else os.path.expanduser("~")
CERT_PATH = os.path.join(BASE_DIR, "cert.pem")
KEY_PATH = os.path.join(BASE_DIR, "key.pem")
PORT = 8000


def ensure_cert():
    if os.path.exists(CERT_PATH) and os.path.exists(KEY_PATH):
        return
    try:
        import cryptography.x509 as x
    except ImportError:
        print("Setting up HTTPS (one-time)...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "cryptography"])
        import cryptography.x509 as x

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(65537, 2048)
    name = x.Name([x.NameAttribute(NameOID.COMMON_NAME, "local-transfer")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=3650))
        .sign(key, hashes.SHA256())
    )
    with open(CERT_PATH, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(KEY_PATH, "wb") as f:
        f.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption(),
            )
        )


def get_active_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 80))
        return s.getsockname()[0]
    except Exception:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


def show_progress(label, cur, tot, start_time):
    pct = min(100.0, cur * 100.0 / tot) if tot else 100.0
    filled = int(pct / 5)
    bar = "#" * filled + "-" * (20 - filled)
    speed = cur / max(time.time() - start_time, 0.001) / 1048576
    print(
        f"\r{label} [{bar}] {pct:5.1f}% ({cur/1048576:.1f}/{tot/1048576:.1f} MB) {speed:.1f} MB/s   ",
        end="",
        flush=True,
    )


def main():
    ensure_cert()

    print("\n1. Send files from PC to phone")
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
    print(f"\nHere is the address https://{ip}:{PORT} open this on your phone in any browser like Chrome\n")
    print("Press Ctrl+C to stop when finished.\n")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.do_GET(head_only=True)

        def do_GET(self, head_only=False):
            if choice == "1":
                if self.path == "/":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    if not head_only:
                        links = "".join(
                            f'<a href="/d/{u.quote(name)}" download '
                            f'style="font-size:20px;display:block;margin:12px 0">Download {name}</a>'
                            for name in files_map
                        )
                        html = f'<meta name="viewport" content="width=device-width"><h3>PC Files:</h3>{links}'
                        self.wfile.write(html.encode("utf-8"))
                else:
                    key = u.unquote(self.path[3:])
                    if key in files_map:
                        path = files_map[key]
                        tot = os.path.getsize(path)
                        cur = 0
                        t0 = time.time()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Disposition", "attachment")
                        self.send_header("Content-Length", str(tot))
                        self.end_headers()
                        if not head_only:
                            with open(path, "rb") as f:
                                while True:
                                    chunk = f.read(65536)
                                    if not chunk:
                                        break
                                    self.wfile.write(chunk)
                                    cur += len(chunk)
                                    show_progress(f"Sending {key[:18]}", cur, tot, t0)
                            print()
                    else:
                        self.send_error(404)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                if not head_only:
                    html = (
                        '<meta name="viewport" content="width=device-width">'
                        "<h3>Send Files to PC:</h3>"
                        '<form method="post" enctype="multipart/form-data">'
                        '<input type="file" name="f" multiple style="font-size:18px;margin:15px 0"><br>'
                        '<button style="font-size:20px;padding:10px 24px">Upload</button>'
                        "</form>"
                    )
                    self.wfile.write(html.encode("utf-8"))

        def do_POST(self):
            ct = self.headers.get("Content-Type", "")
            boundary = ("--" + ct.split("boundary=")[1].strip().strip('"')).encode()
            tot = int(self.headers.get("Content-Length", 0))
            cur = 0
            t0 = time.time()
            buf = bytearray()

            while cur < tot:
                chunk = self.rfile.read(min(65536, tot - cur))
                if not chunk:
                    break
                buf.extend(chunk)
                cur += len(chunk)
                show_progress("Receiving", cur, tot, t0)
            print()

            saved = []
            for part in bytes(buf).split(boundary):
                if b"filename=" in part and b"\r\n\r\n" in part:
                    header, body = part.split(b"\r\n\r\n", 1)
                    raw_name = header.decode("utf-8", "ignore").split("filename=")[1].split("\r\n")[0]
                    filename = os.path.basename(raw_name.strip().strip('"'))
                    if filename:
                        if body.endswith(b"\r\n"):
                            body = body[:-2]
                        with open(os.path.join(save_dir, filename), "wb") as f:
                            f.write(body)
                        saved.append(filename)
                        print(f"Saved: {filename}")

            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            html = (
                f'<meta name="viewport" content="width=device-width">'
                f"<h3>Uploaded {len(saved)} file(s) to PC!</h3>"
                f'<a href="/" style="font-size:18px">Upload more</a>'
            )
            self.wfile.write(html.encode("utf-8"))

    class QuietHTTPSServer(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass

    server = QuietHTTPSServer(("0.0.0.0", PORT), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT_PATH, KEY_PATH)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()