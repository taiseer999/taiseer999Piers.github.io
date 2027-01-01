"""What LibreELEC Hades 3.1 tells of a film: where its file comes from, its real shape, and what happened while it played.

Pure logic, without Kodi, so that it can be tested anywhere. The rules are those of Hades 3.1 (GPL-2.0-or-later,
https://github.com/hadesdevls/LibreELEC-Hades): FileOrigin.h, FilmShape.h and PlaybackLedger.h, written again in Python.
On CoreELEC the shape comes from the film's own Dolby Vision metadata (level 5) only: nothing is measured in the picture.
"""
import re
from urllib.parse import unquote

# ---------------------------------------------------------------- where the file comes from ---
UHD, BD, HDDVD, DVD, WEBDL, WEBRIP, WEB, HDTV, TV, VHS, LD = (
    'UHD Blu-ray', 'Blu-ray', 'HD DVD', 'DVD', 'WEB-DL', 'WEBRip', 'Web', 'HDTV', 'TV', 'VHS', 'LaserDisc')
OF_DISC = ('', UHD, BD, HDDVD, DVD)
# word -> (medium, remux, whether the title of an episode can have that word too)
WORDS = {
    'bluray': (BD, 0, 0), 'blurayrip': (BD, 0, 0), 'bdrip': (BD, 0, 0), 'brrip': (BD, 0, 0), 'bdremux': (BD, 1, 0),
    'blurayremux': (BD, 1, 0), 'bd': (BD, 0, 1), 'bd25': (BD, 0, 0), 'bd50': (BD, 0, 0), 'bd66': (UHD, 0, 0),
    'bd100': (UHD, 0, 0), 'uhdbd': (UHD, 0, 0), 'uhdbluray': (UHD, 0, 0), 'uhdrip': (UHD, 0, 0), 'uhdbdrip': (UHD, 0, 0),
    'uhdremux': (UHD, 1, 0), 'uhdbdremux': (UHD, 1, 0), 'hddvd': (HDDVD, 0, 0), 'hddvdrip': (HDDVD, 0, 0),
    'dvd': (DVD, 0, 1), 'dvd5': (DVD, 0, 0), 'dvd9': (DVD, 0, 0), 'dvdr': (DVD, 0, 0), 'dvdrip': (DVD, 0, 0),
    'dvdremux': (DVD, 1, 0), 'webdl': (WEBDL, 0, 0), 'webrip': (WEBRIP, 0, 0), 'web': (WEB, 0, 1), 'hdtv': (HDTV, 0, 0),
    'hdtvrip': (HDTV, 0, 0), 'uhdtv': (TV, 0, 0), 'sdtv': (TV, 0, 0), 'pdtv': (TV, 0, 0), 'tvrip': (TV, 0, 0),
    'satrip': (TV, 0, 0), 'dvbrip': (TV, 0, 0), 'vhs': (VHS, 0, 1), 'vhsrip': (VHS, 0, 0), 'laserdisc': (LD, 0, 1),
    'ldrip': (LD, 0, 0), 'remux': ('', 1, 0)}
PAIRS = {('blu', 'ray'), ('web', 'dl'), ('web', 'rip'), ('hd', 'dvd'), ('bd', 'rip'), ('br', 'rip'), ('dvd', 'rip'),
         ('dvd', 'r'), ('tv', 'rip'), ('vhs', 'rip'), ('laser', 'disc'), ('ld', 'rip')}
MERGE = ({UHD, BD}, UHD), ({WEB, WEBDL}, WEBDL), ({WEB, WEBRIP}, WEBRIP)
EPISODE = re.compile(r's[0-9]{1,2}(?:e[0-9].*)?|[0-9]{1,2}x[0-9]{2,}')
YEAR = re.compile(r'(?:19|20)[0-9]{2}')


def _words(name):
    small = ''.join(chr(ord(c) + 32) if 'A' <= c <= 'Z' else c for c in name)
    words = re.findall(r'[a-z0-9\u0080-\U0010ffff]+', small)
    i = 0
    while i + 1 < len(words):
        if (words[i], words[i + 1]) in PAIRS:
            words[i] += words.pop(i + 1)
        i += 1
    return words


def _lines(word):
    """The lines of a word that says a resolution ("1080p", "3840x2160", "4k", "uhd"), 0 of any other."""
    if word in ('uhd', '4k'):
        return 2160
    if word == '8k':
        return 4320
    m = re.fullmatch(r'[0-9]{3,}x([0-9]{3,4})|([0-9]{3,4})[pi]', word)
    n = int(m.group(1) or m.group(2)) if m else 0
    return n if 360 <= n <= 4320 else 0


def _of_name(name):
    """(medium, remux, whether there is a technical part, whether it says UHD)"""
    words = _words(name)
    picture = year = episode = None
    uhd = larger = False
    for i, w in enumerate(words[1:], 1):  # the first word is always of the title: "2012", "4K77"
        lines = _lines(w)
        if lines and picture is None:
            picture = i
        uhd = uhd or lines >= 2160
        if picture is None and YEAR.fullmatch(w):
            year = i
        if episode is None and EPISODE.fullmatch(w):
            episode = i
        larger = larger or w.startswith('upscale')
    uhd = uhd and not larger
    technical, medium, remux = picture is not None, '', False
    for i, w in enumerate(words[1:], 1):
        if w not in WORDS:
            continue
        what, is_remux, plain = WORDS[w]
        after_picture = picture is not None and i > picture
        after_year = year is not None and i > year
        after_episode = episode is not None and i > episode
        if not (after_picture or ((after_year and not after_episode) if plain else (after_year or after_episode))):
            continue
        technical, remux = True, remux or bool(is_remux)
        if not what or what == medium:
            continue
        if not medium:
            medium = what
            continue
        both = next((to for pair, to in MERGE if pair == {medium, what}), None)
        if both is None:
            return '', False, True, uhd  # it says two things: nothing is known
        medium = both
    if medium == BD and uhd:
        medium = UHD
    elif medium == UHD and larger:
        medium = BD
    return medium, remux, technical, uhd


def origin(path, width=0, height=0, codec=''):
    """"UHD Blu-ray Remux", "WEB-DL", "Blu-ray disc"; empty where the name of the file is not clear."""
    path = path or ''
    m = re.match(r'([a-z][a-z0-9+.\-]*)://', path, re.I)
    scheme = m.group(1).lower() if m else ''
    structure = ''
    if scheme in ('bluray', 'udf', 'iso9660'):
        # bluray://<the address of the disc, encoded>/BDMV/PLAYLIST/00800.mpls
        structure = BD if scheme == 'bluray' else 'image'
        path = unquote(path[m.end():].split('/', 1)[0])
        for _ in range(2):  # bluray://udf://<image>
            n = re.match(r'(?:udf|iso9660|bluray)://', path, re.I)
            if n:
                path = unquote(path[n.end():].split('/', 1)[0])
        m = re.match(r'([a-z][a-z0-9+.\-]*)://', path, re.I)
        scheme = m.group(1).lower() if m else ''
    elif scheme == 'dvd':
        structure = DVD
    elif scheme == 'stack':
        path = path[m.end():].split(' , ')[0].replace(',,', ',')
        m = re.match(r'([a-z][a-z0-9+.\-]*)://', path, re.I)
        scheme = m.group(1).lower() if m else ''
    if scheme in ('plugin', 'pvr') or path.lower().endswith('.strm'):
        return ''
    if scheme:
        path = path[m.end():]
        if scheme in ('http', 'https', 'dav', 'davs'):
            path = unquote(re.split(r'[?#|]', path, maxsplit=1)[0])
        path = path.partition('/')[2]  # the server is no folder of the film
    parts = [p for p in re.split(r'[/\\]', path) if p]
    if not structure and parts and re.search(r'\.(?:iso|img|udf|nrg)$', parts[-1], re.I):
        structure = 'image'

    folder = ''
    for i, part in enumerate(parts):
        n, last = part.lower(), i + 1 == len(parts)
        if (n == 'bdmv' and not last) or (last and n.endswith('.bdmv')):
            folder = BD
        elif (n == 'video_ts' and not last) or (last and n == 'video_ts.ifo'):
            folder = DVD
        elif n == 'hvdvd_ts' and not last:
            folder = HDDVD
        if folder:
            parts = parts[:i]
            break
    if not folder and structure in (BD, DVD):
        folder = structure
    name = parts[-1] if parts else ''
    if folder:
        uhd = width > 2048 if width else _of_name(name)[3]
        return '%s disc' % (UHD if folder == BD and uhd else folder)
    if not parts:
        return ''

    medium, remux, technical, _ = _of_name(name.rpartition('.')[0] or name)
    if structure == 'image':
        seen = UHD if width > 2048 else BD if height > 576 else DVD if height and codec == 'mpeg2video' else ''
        if not seen and not width:
            seen = medium
        return '%s disc' % seen if seen in OF_DISC[1:] else ''
    if not technical and len(parts) > 1:  # the folder of a film has the name that its file may not have
        medium, remux = _of_name(parts[-2])[:2]
    if remux and medium in OF_DISC:
        return ('%s Remux' % medium).strip()
    return medium


# ---------------------------------------------------------------- the shape of the film ---
class Shape:
    """The film without the black bars that are in its pictures, as its Dolby Vision metadata (level 5) say it.

    Offsets of zero say nothing, because many encodes write them whatever the picture has; they do once the same film
    has said bars: then the picture opens to the whole frame.
    """

    def __init__(self):
        self.tells, self.width, self.height, self.ratio = False, 0, 0, 0.0

    def told(self, offsets, width, height, shown=0.0):
        """offsets: left, right, top, bottom, or None; shown: the ratio of the whole picture on the screen."""
        self.width, self.height, self.ratio = 0, 0, 0.0
        if width <= 0 or height <= 0 or not offsets or not all(isinstance(v, int) and v >= 0 for v in offsets):
            return
        w, h = width - offsets[0] - offsets[1], height - offsets[2] - offsets[3]
        if w <= 0 or h <= 0:
            return
        self.tells = self.tells or any(offsets)
        if not self.tells:
            return
        pixel = shown * height / width if shown else 1.0
        if not 0.5 < pixel < 2.0 or abs(pixel - 1.0) < 0.01:
            pixel = 1.0  # a rounded "1.78:1" makes no other pixels
        self.width, self.height, self.ratio = w, h, w * pixel / h

    def text(self):
        return '%dx%d (%.2f:1)' % (self.width, self.height, self.ratio) if self.ratio else ''


class Shapes:
    """Where the film opens or closes its picture, each time with its minute (a scene of 1.90:1 in a film of 2.39:1)."""
    STAYS, JOINS, SAME, JUMP = 8.0, 3.0, 0.01, 2.0

    def __init__(self):
        self.entries, self.last = [], None
        self._forget(0.0)

    def _forget(self, film):
        self.ratio = self.new = self.new_film = self.new_seen = 0.0
        self.start = film

    def _same(self, one, other):
        return other > 0 and abs(one / other - 1.0) <= self.SAME

    def take(self, now, film, ratio):
        last, self.last = self.last, (now, film)
        if last is None:
            self._forget(film)
        else:
            moved, passed = film - last[1], now - last[0]
            if moved < 0 or moved > passed + self.JUMP or ratio <= 0:
                self._forget(film)  # a jump, or nobody says it now: nothing is told of what was not seen
                return
        if ratio <= 0:
            return
        if self._same(ratio, self.ratio):
            if self.new and film - self.new_seen >= self.JOINS:
                self.new = 0.0
            return
        if not self._same(ratio, self.new):
            self.new, self.new_film = ratio, film
        self.new_seen = film
        if film - self.new_film < self.STAYS:
            return
        if self.ratio > 0 and not any(abs(e[1] - self.new_film) <= self.JOINS and e[2] == round(self.new, 2)
                                      for e in self.entries):
            self.entries = self.entries[-299:] + [('shape', self.new_film, round(self.new, 2))]
        self.ratio, self.new = self.new, 0.0


# ---------------------------------------------------------------- what happened ---
class Ledger:
    """Pictures lost, waits for data and changes of the output. What is lost at a start, after a jump or a pause is
    normal: it is counted apart, and is no event."""
    SETTLE, GAP, TOGETHER, MOST = 5.0, 5.0, 10.0, 100

    def __init__(self):
        self.entries, self.last = [], None
        self.played, self.lost, self.early, self.waits = 0.0, 0, 0, 0
        self.settled = self.lost_at = 0.0
        self.output = self.new_output = ''
        self.new_at = self.new_film = 0.0

    def take(self, now, film, steady, waiting, dropped, output):
        """dropped: the counter of the decoder, or None; output: what goes out ('dv', 'pq'...), '' when not known."""
        if self.last is None:
            self.settled = now + self.SETTLE
            self.early += dropped or 0
            self.last = (now, film, waiting, dropped)
            return
        at, before, was_waiting, count = self.last
        gap, moved = now - at, film - before
        was_settled = now >= self.settled
        jumped = moved < -0.5 or moved > gap + 2.0
        if waiting and not was_waiting and was_settled and not jumped:
            self.waits += 1
            self._add('wait', before, 1)
        if dropped is None or count is None:
            more = 0
        else:
            more = dropped - count if dropped >= count else dropped  # the decoder began again
        if not steady or waiting or jumped or gap > self.GAP or gap < 0 or (dropped or 0) < (count or 0):
            self.settled = now + self.SETTLE
            self.early += more
        else:
            self.played += gap
            if more and not was_settled:
                self.early += more
            elif more:
                self.lost += more
                if self.entries and self.entries[-1][0] == 'lost' and now - self.lost_at < self.TOGETHER:
                    self.entries[-1] = ('lost', self.entries[-1][1], self.entries[-1][2] + more)
                else:
                    self._add('lost', before, more)
                self.lost_at = now
        if output and output != self.output:
            if output != self.new_output:
                self.new_output, self.new_at, self.new_film = output, now, film
            elif now - self.new_at >= self.SETTLE:
                if self.output:
                    self._add('output', self.new_film, output)
                self.output = output
        elif output:
            self.new_output = ''
        # a counter that could not be read this time is not a counter of zero
        self.last = (now, film, waiting, count if dropped is None else dropped)

    def _add(self, kind, film, what):
        self.entries = self.entries[1 - self.MOST:] + [(kind, film, what)]


class Watch:
    """One film, from its start."""

    def __init__(self, key):
        self.key, self.shape, self.shapes, self.ledger = key, Shape(), Shapes(), Ledger()

    def report(self, rows=8):
        """What the window needs, in a form that JSON can carry; the last thing first."""
        faults = self.ledger.entries[-rows:]
        room = rows - len(faults)
        every = faults + (self.shapes.entries[-room:] if room else [])
        every.sort(key=lambda e: e[1])
        return {'key': self.key, 'played': round(self.ledger.played), 'lost': self.ledger.lost,
                'early': self.ledger.early, 'waits': self.ledger.waits, 'tells': self.shape.tells,
                'events': [[k, round(t), w] for k, t, w in reversed(every)]}


def clock(seconds):
    s = int(seconds)
    return '%d:%02d:%02d' % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else '%d:%02d' % (s // 60, s % 60)


TEXT = {
    'en': {'lost': 'Pictures lost: %s', 'wait': 'Waited for data', 'shape': 'The picture changes to %s',
           'output': 'Goes out as %s', 'in': '%d in %s', 's': '%d s', 'min': '%d min',
           'early': 'At the start or after a jump: %d', 'disc': '%s disc', 'time': '1 time', 'times': '%d times', 'never': 'Never'},
    'hu': {'lost': 'Elveszett képek: %s', 'wait': 'Adatra várt', 'shape': 'A kép erre vált: %s',
           'output': 'Kimenet: %s', 'in': '%d / %s', 's': '%d mp', 'min': '%d perc',
           'early': 'Induláskor vagy ugrás után: %d', 'disc': '%s lemez', 'time': '1 alkalom', 'times': '%d alkalom', 'never': 'Soha'},
}
OUTPUT = {'dv': 'Dolby Vision', 'pq': 'HDR10', 'hdr10plus': 'HDR10+', 'hlg': 'HLG', 'sdr': 'SDR', 'hdrgamma': 'HDR'}


def properties(report, lang, counted=True):
    """The hades.* properties of a report (without the prefix)."""
    t, p = TEXT.get(lang, TEXT['en']), {}
    if counted:
        played = report['played']
        p['ev.lost'] = t['in'] % (report['lost'], t['s'] % played if played < 60 else t['min'] % (played // 60))
        if report['early']:
            p['ev.lostearly'] = t['early'] % report['early']
    if report['waits']:
        p['conn.out'] = t['time'] if report['waits'] == 1 else t['times'] % report['waits']
    elif report['played'] >= 5:
        p['conn.out'] = t['never']
    for i, (kind, film, what) in enumerate(report['events'][:8], 1):
        text = t['wait'] if kind == 'wait' else t[kind] % (
            '%.2f:1' % what if kind == 'shape' else OUTPUT.get(what, what))
        p['ev.%d.time' % i], p['ev.%d.text' % i], p['ev.%d.kind' % i] = clock(film), text, kind
    return p
