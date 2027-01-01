"""The picture that is on the screen, read from Kodi: how bright it is now, and a small one for the television of the room.

CoreELEC 22 gives an add-on the picture of the video since December 2026 (RenderCapture: the video layer, without what Kodi
draws over it). It comes as SDR of 8 bits. For HDR10, HDR10+ and HLG Kodi makes that with one curve (Hable, white at the
brightest point that the film states, at the brightest channel of a pixel: utils/AMLCaptureConvert.cpp), so the curve can be
gone back: nits out of a byte. What is measured is a small picture: a bright point of a few pixels is darker in it.
"""
import bisect
import collections
import json
import os
import shutil
import tempfile
import threading
import time

import xbmc

try:
    from PIL import Image, ImageChops, ImageDraw
except Exception:  # without it there is no picture, and the window is as it was before
    Image = None

WIDE, TALL = 384, 216
KEEP, LEAST = 120.0, 15.0  # seconds in the graph: at the most, and when the window has just been opened
GREY, CREAM, LINE = (0x8E, 0x99, 0xAD, 255), (0xFF, 0xDE, 0xB3, 255), (0x4A, 0x4E, 0x57, 255)


def pq(nits):
    """Where a brightness stands on the scale of PQ, 0 to 1."""
    y = (max(nits, 0.0) / 10000.0) ** 0.1593017578125
    return ((0.8359375 + 18.8515625 * y) / (1 + 18.6875 * y)) ** 78.84375


def unpq(v):
    p = max(v, 0.0) ** (1 / 78.84375)
    return 10000.0 * (max(p - 0.8359375, 0.0) / (18.8515625 - 18.6875 * p)) ** (1 / 0.1593017578125)


def _hable(x):
    return (x * (0.15 * x + 0.05) + 0.004) / (x * (0.15 * x + 0.5) + 0.06) - 0.02 / 0.3


def nits_of(kind, peak):
    """What each of the 256 values of a channel stands for. kind: 'pq', 'hlg' or 'sdr'; peak: where the curve has its white."""
    if kind == 'sdr':
        return [100.0 * (v / 255.0) ** 2.4 for v in range(256)]
    white = _hable(peak / 50.0)
    steps = [unpq(pq(peak) * i / 4000.0) for i in range(4001)]
    codes = [(max(_hable(n / 50.0), 0.0) / white) ** (1 / 2.2) * 255.0 for n in steps]
    return [0.0] + [steps[min(4000, bisect.bisect_left(codes, v))] for v in range(1, 256)]


def measure(picture, table):
    """(brightest, average, darkest) in nits, and how many pixels have each value: of the brightest channel, as MaxCLL is."""
    r, g, b = picture.split()[:3]
    seen = ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()
    count = sum(seen)
    top = low = 0
    left = 3  # (one pixel alone may be noise)
    for v in range(255, -1, -1):
        left -= seen[v]
        if left <= 0:
            top = v
            break
    for v in range(256):
        if seen[v]:
            low = v
            break
    return table[top], sum(n * table[v] for v, n in enumerate(seen)) / count, table[low], seen


def text(nits):
    """In the manner of the Dolby Vision page."""
    return '%d' % round(nits) if nits >= 10 else '%.1f' % nits if nits >= 1 else '%.2f' % nits if nits >= 0.01 else '0'


def span(points):
    return max(LEAST, min(KEEP, points[-1][0] - points[0][0])) if points else LEAST


def course(points, wide, tall):
    """The brightest point and the average since the window is open, two minutes at the most; the right edge is now."""
    now, long_ = points[-1][0] if points else 0.0, span(points)
    im = Image.new('RGBA', (wide, tall), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    for which, colour in ((1, GREY), (2, CREAM)):
        runs, last = [[]], None
        for p in points:
            if last is not None and p[0] - last > 4.0:
                runs.append([])
            last = p[0]
            runs[-1].append((wide - 1 - (now - p[0]) / long_ * wide, tall - 2 - pq(p[which]) * (tall - 2)))
        for run in runs:
            if len(run) > 1:
                draw.polygon([(run[0][0], tall)] + run + [(run[-1][0], tall)], fill=colour)
    draw.line([(0, tall - 1), (wide, tall - 1)], fill=LINE)
    return im


def spread(seen, table, wide, tall):
    """How much of the picture has which brightness: dark on the left, 10000 nits at the right edge."""
    bins = [0.0] * 128
    last = pq(table[0])
    for v in range(256):
        here = pq(table[v])
        a, b = last * 127, here * 127  # (a value stands for all that lies between it and the one before)
        last = here
        first, end = int(a), int(b)
        for k in range(first, end + 1):
            bins[k] += seen[v] / (end - first + 1)
    smooth = [sum(bins[max(0, min(127, i + d))] * w for d, w in ((-2, 1), (-1, 3), (0, 4), (1, 3), (2, 1))) / 12 for i in range(128)]
    most = max(smooth) or 1.0
    im = Image.new('RGBA', (wide, tall), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    top = [(i * (wide - 1) / 127.0, tall - 2 - (v / most) ** 0.5 * (tall - 6)) for i, v in enumerate(smooth)]
    draw.polygon([(0, tall)] + top + [(wide, tall)], fill=GREY)
    draw.line([(0, tall - 1), (wide, tall - 1)], fill=LINE)
    return im


def waveform(picture, table, wide, tall):
    """The picture from its left to its right edge, and how bright each colour is there; what is higher is brighter."""
    w, h, rows = 192, 54, 72
    small = picture.resize((w, h), Image.BILINEAR)
    where = [rows - 1 - min(rows - 1, int(pq(n) * rows)) for n in table]
    planes = []
    for channel in small.split()[:3]:
        data, out = channel.tobytes(), bytearray(w * rows)
        for i, v in enumerate(data):
            k = where[v] * w + i % w
            if out[k] < 220:
                out[k] += 35
        planes.append(Image.frombytes('L', (w, rows), bytes(out)))
    strong = ImageChops.lighter(ImageChops.lighter(planes[0], planes[1]), planes[2])
    planes = [p.point(lambda v: min(255, 60 + v)) for p in planes]
    im = Image.merge('RGBA', planes + [strong.point(lambda v: min(255, v * 2))])
    return im.resize((wide, tall), Image.BILINEAR)


def _solve(rows):
    """Gauss, for the eight numbers of a perspective."""
    n = len(rows)
    for i in range(n):
        k = max(range(i, n), key=lambda j: abs(rows[j][i]))
        rows[i], rows[k] = rows[k], rows[i]
        for j in range(n):
            if j != i:
                f = rows[j][i] / rows[i][i]
                rows[j] = [a - f * b for a, b in zip(rows[j], rows[i])]
    return [rows[i][n] / rows[i][i] for i in range(n)]


class Television:
    """Puts the film on the television of the room, which stands elsewhere in each picture of the turn."""
    FILM = (160, 90)

    def __init__(self, folder):
        with open(os.path.join(folder, 'screen.json'), encoding='ascii') as f:
            d = json.load(f)
        (self.x, self.y, self.w, self.h), self.quads = d['box'], d['quads']
        self.masks = Image.open(os.path.join(folder, 'screen.png')).convert('L')
        self.known = {}

    def _place(self, k):
        if k not in self.known:
            fw, fh = self.FILM
            rows = []
            for (x, y), (u, v) in zip(self.quads[k], ((0, 0), (fw, 0), (fw, fh), (0, fh))):
                rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
                rows.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
            at = (k % 15 * self.w, k // 15 * self.h)
            self.known[k] = _solve(rows), self.masks.crop(at + (at[0] + self.w, at[1] + self.h))
        return self.known[k]

    def on(self, room, k, film):
        """room: a picture of it (RGB), which is changed; k: which one; film: of the size FILM."""
        how, mask = self._place(min(k, len(self.quads) - 1))
        room.paste(film.transform((self.w, self.h), Image.PERSPECTIVE, how, Image.BILINEAR), (self.x, self.y), mask)


class Eye:
    """Looks at the picture while the window is open."""

    def __init__(self, page):
        self.page = page  # -> the number of the page that is shown
        self.lock = threading.Lock()
        self.points, self.now, self.seen, self.table, self.key = collections.deque(), None, None, None, None
        self.film, self.count, self.small, self.works = None, 0, None, False
        self.folder, self.n, self.files = '', 0, collections.deque()

    def scale(self, kind, peak):
        """Told by the window: how to read a byte; kind '' where that is not known."""
        key = (kind, round(peak)) if kind else None
        if key != self.key:
            table = nits_of(kind, peak) if kind else None
            with self.lock:
                self.key, self.table = key, table
                self.points.clear()
                self.now = None

    def _take(self, raw, aspect):
        im = Image.frombuffer('RGBA', (WIDE, TALL), raw, 'raw', 'BGRA', 0, 1).convert('RGB')
        if not self.works:
            if not any(hi for _, hi in im.getextrema()):  # (a film may begin black; and a Kodi that cannot do it gives this too)
                return
            self.works = True
            xbmc.log('script.hades.ppi.ce: the picture of the film can be read', xbmc.LOGINFO)
        fw, fh = Television.FILM
        if aspect and not 1.70 < aspect < 1.86:  # the television of the room is 16:9
            w, h = (fw, max(2, round(fw / aspect))) if aspect > fw / fh else (max(2, round(fh * aspect)), fh)
            film = Image.new('RGB', (fw, fh))
            film.paste(im.resize((w, h), Image.BILINEAR), ((fw - w) // 2, (fh - h) // 2))
        else:
            film = im.resize((fw, fh), Image.BILINEAR)
        with self.lock:
            self.film, self.small, self.count = film, im, self.count + 1
            if self.table:
                hi, mid, low, self.seen = measure(im, self.table)
                now = time.monotonic()
                self.now = (hi, mid, low)
                self.points.append((now, hi, mid))
                while now - self.points[0][0] > KEEP:
                    self.points.popleft()

    def run(self, open_):
        """open_: whether the window is still there."""
        if Image is None:
            xbmc.log('script.hades.ppi.ce: no script.module.pil: the picture of the film is not read', xbmc.LOGINFO)
            return
        mon, failed, ask = xbmc.Monitor(), 0, True
        try:
            look = xbmc.RenderCapture()
            while open_() and failed < 12:
                start = time.monotonic()
                if ask:  # (it goes on by itself then)
                    look.capture(WIDE, TALL)
                raw = look.getImage(1000)
                ask = len(raw) != WIDE * TALL * 4
                if not ask:
                    self._take(bytes(raw), look.getAspectRatio())
                    failed = 0
                elif not xbmc.getCondVisibility('Player.Paused | Player.Caching | Player.Seeking'):
                    failed += 1
                page = self.page()
                wait = 0.2 if page == '5558' else 0.33 if page == '5555' else 0.5 if not self.works else 1.0
                if mon.waitForAbort(max(0.03, wait - (time.monotonic() - start))):
                    return
            if failed and not self.works:
                xbmc.log('script.hades.ppi.ce: this Kodi gives no picture of the film', xbmc.LOGINFO)
            if failed:  # (nothing old stays on the screen)
                self.works, self.film = False, None
        except Exception as e:
            xbmc.log('script.hades.ppi.ce: the picture of the film: %r' % (e,), xbmc.LOGWARNING)

    def latest(self):
        with self.lock:
            return self.now if self.works and self.table else None

    def save(self, im, kind):
        """A file that Kodi has not seen: it knows a picture by its name. In the memory of the box, not on its card."""
        if not self.folder:
            self.folder = tempfile.mkdtemp(prefix='hppi_')
        self.n += 1
        path = os.path.join(self.folder, '%06d.%s' % (self.n, kind))
        if kind == 'jpg':
            im.save(path, quality=88)
        else:
            im.save(path, compress_level=1)
        self.files.append(path)
        if len(self.files) > 40:
            try:
                os.remove(self.files.popleft())
            except OSError:
                pass
        return path

    def charts(self):
        """For the page: the seconds of the graph, the graph, how the light is spread, and the waveform."""
        with self.lock:
            if not (self.works and self.table and self.seen):
                return None
            points, seen, table, im = list(self.points), self.seen, self.table, self.small
        return (round(span(points)), self.save(course(points, 1612, 116), 'png'), self.save(spread(seen, table, 812, 128), 'png'),
                self.save(waveform(im, table, 812, 128), 'png'))

    def clear(self):
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = ''
