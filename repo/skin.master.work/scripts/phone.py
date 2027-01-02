# -*- coding: utf-8 -*-
"""MasterWork 0.77.0: the phone as a keyboard - a QR code on the TV, a small page on the phone.

    QrWindow      the window with the QR code (xml/MasterWork_Phone.xml)
    KeyServer     serves one form in the home network while that window is open, and only then

The page has an address nobody can guess (it is in the QR code), is only reachable in the home network and never shows a
key that is already there, only its last four characters. Standard library only.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import html
import os
import secrets
import socket
import socketserver
import struct
import threading
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import xbmc
from arabic import AR, ar
import xbmcaddon
import xbmcgui
import xbmcvfs

NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"        # without the ones that look alike: the address can be typed too
MAX_BODY = 8192
MAX_WRONG = 40


def t(en, nl):
    return nl if NL else ar(en)


def log(text):
    xbmc.log(f"[skin.master.work] phone: {text}", xbmc.LOGINFO)


# ----------------------------------------------------------------------------- the QR code (byte mode, level L)
# version: (data codewords, error correction codewords per block, blocks, place of the alignment pattern)
_QR = {1: (19, 7, 1, 0), 2: (34, 10, 1, 18), 3: (55, 15, 1, 22), 4: (80, 20, 1, 26), 5: (108, 26, 1, 30), 6: (136, 18, 2, 34)}


def _ecc(data, count):
    exp, x = [], 1
    for _ in range(255):
        exp.append(x)
        x = (x << 1) ^ (0x11D if x & 0x80 else 0)
    lg = {v: i for i, v in enumerate(exp)}

    def mul(a, b):
        return exp[(lg[a] + lg[b]) % 255] if a and b else 0
    gen = [1]
    for i in range(count):
        gen = [(gen[j] if j < len(gen) else 0) ^ (mul(gen[j - 1], exp[i]) if j else 0) for j in range(len(gen) + 1)]
    rest = list(data) + [0] * count
    for i in range(len(data)):
        lead = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= mul(g, lead)
    return rest[-count:]


def qr_matrix(text):
    """Rows of 0 / 1, without the white edge."""
    raw = text.encode("utf-8")
    version = next(v for v in _QR if len(raw) + 2 <= _QR[v][0])
    size_data, count, blocks, align = _QR[version]
    bits = "0100" + format(len(raw), "08b") + "".join(format(b, "08b") for b in raw) + "0000"
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)][:size_data]
    data += [(0xEC, 0x11)[i % 2] for i in range(size_data - len(data))]
    step = size_data // blocks
    parts = [data[i * step:(i + 1) * step] for i in range(blocks)]
    checks = [_ecc(p, count) for p in parts]
    stream = [p[i] for i in range(step) for p in parts] + [c[i] for i in range(count) for c in checks]
    bits = "".join(format(b, "08b") for b in stream) + "0" * 7

    n = 17 + 4 * version
    grid = [[None] * n for _ in range(n)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    ring = max(abs(r - 3), abs(c - 3))
                    grid[r0 + r][c0 + c] = int(ring in (0, 1, 3))
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    if align:
        for r in range(-2, 3):
            for c in range(-2, 3):
                grid[align + r][align + c] = int(max(abs(r), abs(c)) != 1)
    for i in range(8, n - 8):
        grid[6][i] = grid[i][6] = 1 - i % 2
    fmt = (0b01 << 3) | 0                           # level L, mask 0
    rem = fmt << 10
    for i in range(14, 9, -1):
        if rem >> i & 1:
            rem ^= 0b10100110111 << (i - 10)
    fmt = ((fmt << 10) | rem) ^ 0b101010000010010
    one = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
    two = [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]
    for i in range(15):
        bit = fmt >> (14 - i) & 1
        for r, c in (one[i], two[i]):
            grid[r][c] = bit
    grid[n - 8][8] = 1
    pos, up, col = 0, True, n - 1
    while col > 0:
        if col == 6:
            col -= 1
        for r in (range(n - 1, -1, -1) if up else range(n)):
            for c in (col, col - 1):
                if grid[r][c] is None:
                    grid[r][c] = (int(bits[pos]) if pos < len(bits) else 0) ^ int((r + c) % 2 == 0)
                    pos += 1
        up = not up
        col -= 2
    return grid


def qr_png(text, path, scale=12, edge=4):
    rows = qr_matrix(text)
    n = len(rows) + 2 * edge
    full = [[0] * n] * edge + [[0] * edge + row + [0] * edge for row in rows] + [[0] * n] * edge
    raw = b"".join((b"\0" + b"".join((b"\0" if dot else b"\xff") * scale for dot in row)) * scale for row in full)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n * scale, n * scale, 8, 0, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ----------------------------------------------------------------------------- the window
class QrWindow(xbmcgui.WindowXMLDialog):
    """Shows a QR code; work(window) runs beside it and may set status() and close it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args)
        self.words = kwargs
        self.closed = threading.Event()
        self.worker = None

    def onInit(self):
        for name in ("heading", "body", "url", "qr", "note"):
            self.setProperty(name, self.words.get(name, ""))
        self.setProperty("button", t("Done", "Klaar"))
        short = len(self.words.get("url", "")) <= 48        # nobody types a longer one, and it does not fit
        self.setProperty("or", t("Or open this address:", "Of open dit adres:") if short else "")
        if not short:
            self.setProperty("url", "")
        self.status(self.words.get("status", ""))
        self.setFocusId(9)
        work = self.words.get("work")
        if work and not self.worker:
            self.worker = threading.Thread(target=self._run, args=(work,), daemon=True)
            self.worker.start()

    def _run(self, work):
        try:
            work(self)
        except Exception as error:  # noqa: BLE001
            log(f"window: {type(error).__name__}: {error}")

    def status(self, text, good=None):
        self.setProperty("status", text)
        self.setProperty("state", {True: "ok", False: "bad"}.get(good, ""))

    def finish(self):
        self.closed.set()
        self.close()

    def onClick(self, control_id):
        if control_id == 9:
            self.finish()

    def onAction(self, action):
        if action.getId() in (9, 10, 92, 216):
            self.finish()


def show(heading, body, url, note="", status="", work=None):
    """The QR window for url; returns when it is closed."""
    folder = xbmcvfs.translatePath("special://temp/")
    path = os.path.join(folder, f"masterwork_qr_{secrets.token_hex(4)}.png")      # a new name: Kodi keeps textures
    try:
        qr_png(url, path)
    except (OSError, StopIteration) as error:       # too long for the code: the address is on the screen as well
        log(f"qr: {type(error).__name__}")
        path = ""
    window = QrWindow("MasterWork_Phone.xml", xbmcaddon.Addon("skin.master.work").getAddonInfo("path"), "Default", "xml",
                      heading=heading, body=body, url=url, qr=path, note=note, status=status, work=work)
    try:
        window.doModal()
    finally:
        window.closed.set()
        if window.worker:
            window.worker.join(12)
        del window
        if path:
            try:
                os.remove(path)
            except OSError:
                pass


# ----------------------------------------------------------------------------- the page
CSS = """*{box-sizing:border-box}body{font-family:system-ui,sans-serif;background:#0e1013;color:#eef0f3;margin:0 auto;
padding:20px 16px 48px;max-width:560px;line-height:1.5}h1{font-size:1.35rem;margin:4px 0}p{color:#a9b0ba;margin:0 0 14px}
section{background:#191c21;border-radius:14px;padding:14px 16px 16px;margin:12px 0}h2{font-size:1.05rem;margin:0}
small{color:#a9b0ba;display:block;margin:2px 0 10px}input{width:100%;padding:13px;font:1rem ui-monospace,monospace;color:#fff;
background:#0e1013;border:1px solid #474e59;border-radius:10px;direction:ltr;text-align:left}
input:focus{outline:2px solid #a78bfa;border-color:transparent}a{color:#c4b5fd;display:inline-block;padding:10px 0 0}
button{width:100%;padding:15px;border:0;border-radius:12px;background:#a78bfa;color:#14101f;font:600 1.05rem system-ui;
margin-top:8px}.m{border-radius:10px;padding:9px 12px;margin:0 0 10px}.ok{background:#143524;color:#a5ebc4}
.bad{background:#43201f;color:#ffc2bd}.wait{background:#3a3016;color:#f6dc9a}"""


def page(title, body):
    way = "rtl" if AR else "ltr"
    lang = "ar" if AR else ("nl" if NL else "en")
    return (f'<!doctype html><html lang="{lang}" dir="{way}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">'
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>{body}"
            "</body></html>").encode("utf-8")


class _Handler(BaseHTTPRequestHandler):
    timeout = 8
    server_version, sys_version = "MasterWork", ""

    def log_message(self, *args):                   # the address is a secret: not in kodi.log
        pass

    def answer(self, code, body):
        self.send_response(code)
        for name, value in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))),
                            ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def known(self):
        srv = self.server
        if srv.wrong < MAX_WRONG and secrets.compare_digest(self.path.split("?")[0].encode("utf-8", "replace"), srv.path.encode()):
            return True
        if self.path != "/favicon.ico":
            srv.wrong += 1
        self.answer(404, page("MasterWork", ""))
        return False

    def do_GET(self):
        if self.known():
            self.answer(200, self.server.form({}))

    def do_POST(self):
        if not self.known():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if not 0 < size <= MAX_BODY:
            self.answer(400, self.server.form({}))
            return
        sent = urllib.parse.parse_qs(self.rfile.read(size).decode("utf-8", "replace"))
        self.answer(200, self.server.form(self.server.take({k: v[0].strip() for k, v in sent.items() if v[0].strip()})))


def lan_ip():
    """The address of this box in the home network ('' without one)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))          # sends nothing; tells which address the network uses
            found = sock.getsockname()[0]
    except OSError:
        found = ""
    if not found or found.startswith(("127.", "0.")):
        found = (xbmc.getIPAddress() or "").strip()
    return "" if not found or found.startswith(("127.", "0.", "169.254.")) or ":" in found else found


class KeyServer(ThreadingHTTPServer):
    daemon_threads = False                          # server_close() waits for them: no thread outlives the script
    allow_reuse_address = True

    def __init__(self, ip, fields, save):
        """fields() -> [(id, name, what it is for, where to get it, '••••1234' or '')]; save({id: key}) -> {id: (ok, text)}"""
        super().__init__((ip, 0), _Handler)
        self.path = "/" + "".join(secrets.choice(LETTERS) for _ in range(10))
        self.url = f"http://{ip}:{self.server_address[1]}{self.path}"
        self.fields, self.save, self.wrong, self.on_result = fields, save, 0, None
        self.busy = threading.Lock()

    def server_bind(self):                          # without HTTPServer's reverse DNS lookup, which can take many seconds
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        log("a request broke off")

    def take(self, sent):
        known = {f[0] for f in self.fields()}
        sent = {k: v for k, v in sent.items() if k in known}
        if not sent:
            return {}
        with self.busy:
            done = self.save(sent)
        if self.on_result:
            self.on_result(done)
        return done

    def form(self, done):
        out = [f"<p>{html.escape(t('Fill in only the keys you want to add or replace. An empty box changes nothing.', 'Vul alleen de sleutels in die je wilt toevoegen of vervangen. Een leeg vak verandert niets.'))}</p>",
               '<form method="post" autocomplete="off">']
        for key, name, why, link, now in self.fields():
            out.append(f'<section><h2><label for="{key}">{html.escape(name)}</label></h2><small>{html.escape(why)}</small>')
            if key in done:
                good, text = done[key]
                out.append(f'<div class="m {"ok" if good else "wait" if good is None else "bad"}" role="status">{html.escape(text)}</div>')
            hint = f"{t('Saved', 'Opgeslagen')} {now}" if now else t("Paste the key here", "Plak de sleutel hier")
            out.append(f'<input id="{key}" name="{key}" maxlength="256" placeholder="{html.escape(hint)}" autocapitalize="off" '
                       'autocorrect="off" spellcheck="false" autocomplete="off">'
                       f'<a href="{html.escape(link)}" target="_blank" rel="noopener noreferrer">'
                       f'{html.escape(t("Get the key", "Sleutel ophalen"))}</a></section>')
        out.append(f"<button>{html.escape(t('Check and save', 'Controleren en opslaan'))}</button></form>")
        return page(t("MasterWork - accounts", "MasterWork - accounts"), "".join(out))
