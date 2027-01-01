"""The brightness of the film as a picture: its brightest point and its average, along its whole length.

In LibreELEC Hades the core draws it. Here the service notes level 1 of the Dolby Vision metadata while the film plays
(ceinfo.Recorder), and this makes a PNG of what it has, with nothing but the standard library. The height is that of PQ,
as the numbers beside it in the window (4000, 1000 and 100 nits).
"""
import base64
import struct
import zlib

WIDE, TALL = 1024, 116
# nothing, the brightest point, the average, the line under them: RGBA, which every Kodi reads
COLOURS = (bytes(4), b'\x8e\x99\xad\xff', b'\xff\xde\xb3\xff', b'\x4a\x4e\x57\xff')


def pack(peaks, means):
    return base64.b64encode(bytes(peaks) + bytes(means)).decode('ascii')


def unpack(text):
    raw = base64.b64decode(text or '')
    return (raw[:WIDE], raw[WIDE:]) if len(raw) == 2 * WIDE else None


def _filled(row, most):
    """Columns that nobody looked at, between two that somebody did and that are near, go from one to the other."""
    out, last = bytearray(row), None
    for x, v in enumerate(row):
        if not v:
            continue
        if last is not None and 1 < x - last <= most:
            a = row[last]
            for k in range(last + 1, x):
                out[k] = a + (v - a) * (k - last) // (x - last)
        last = x
    return out


def _chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(peaks, means, most=4):
    """peaks, means: a byte for each column, PQ from 1 to 255; 0 where that part of the film was not seen."""
    hi, lo = ([v * TALL // 255 for v in _filled(row, most)] for row in (peaks, means))
    rows = []
    for y in range(TALL - 1, 0, -1):  # from the top; the last row is the line under it
        rows.append(b'\0' + b''.join([COLOURS[2 if b > y else 1 if a > y else 0] for a, b in zip(hi, lo)]))
    rows.append(b'\0' + COLOURS[3] * WIDE)
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', struct.pack('>IIBBBBB', WIDE, TALL, 8, 6, 0, 0, 0))
            + _chunk(b'IDAT', zlib.compress(b''.join(rows), 6)) + _chunk(b'IEND', b''))


class Light:
    """What is noted of one film."""

    def __init__(self):
        self.peaks, self.sums, self.times = [0] * WIDE, [0] * WIDE, [0] * WIDE
        self.peak, self.total, self.count, self.step = 0, 0.0, 0, 1

    def take(self, film, length, l1):
        """l1: the level 1 block: min_pq, avg_pq and max_pq (12 bits), and the same in nits."""
        hi, mid = l1.get('max_pq'), l1.get('avg_pq')
        if length <= 0 or not 0 <= film <= length or not hi or mid is None:
            return
        x = min(WIDE - 1, int(film / length * WIDE))
        # (looked at every other second: in a short film that is more than one column)
        self.step = max(4, int(WIDE * 2.0 / length * 2.5) + 1)
        self.peaks[x] = max(self.peaks[x], max(1, min(255, round(hi * 255 / 4095))))
        self.sums[x] += min(4095, mid)
        self.times[x] += 1
        self.peak = max(self.peak, l1.get('max_nits') or 0)
        self.total += l1.get('avg_nits') or 0
        self.count += 1

    def report(self):
        means = [max(1, round(s / n * 255 / 4095)) if n else 0 for s, n in zip(self.sums, self.times)]
        return {'rows': pack(self.peaks, means), 'step': self.step, 'peak': round(self.peak),
                'mean': round(self.total / self.count, 1 if self.total < 10 * self.count else None)} if self.count else None
