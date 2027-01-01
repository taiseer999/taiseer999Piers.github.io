import json
import os
import sys
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs
import ask
import ceinfo
import graph
import hvars
import look
import output
import skinfile

ACTION_PREVIOUS_MENU = 10
ACTION_NAV_BACK = 92
PROP = 'hades_ppi_window.open'
SHOW = 'hades_ppi_window.show'
CLOSE = 'hades_ppi_window.close'  # set by the buttons that open a list: the window goes first
STARTING = 'hades_ppi_window.starting'  # a press is opening the window already (a quick second press is ignored)
# the keys that open the window close it too: O, and the key of the keymap files that is bound to it.
# The Down arrow is not here: it moves to the buttons below, and closes the window from the last one (see the template).
KEYS = (0xF04F, 0xF06F)

# The window takes the keys while it is shown; the ones the video would use are passed on.
FORWARD = {
    12: 'PlayerControl(Play)', 13: 'PlayerControl(Stop)',
    79: 'PlayerControl(Play)', 229: 'PlayerControl(Play)',
}

CURRENT = None
VARS = None
VALUES = None  # ceinfo.Provider: the hades.* properties
_logged = 0


WISH = {'line': '', 'heights': '', 'moves': True}  # the settings of the add-on that are needed while it is open
NAMES = {}  # of the languages, by their code


def _wishes():
    addon = xbmcaddon.Addon(look.ID)
    WISH['line'] = output.words()['on' if addon.getSetting('info_line') == 'true' else 'no']
    WISH['heights'] = addon.getSetting('atmos_heights')
    # (the pictures of the moving room are on the colour of Hades)
    WISH['moves'] = addon.getSetting('room_moves') != 'false' and addon.getSetting('theme') != 'own'


def _home():
    return xbmcgui.Window(10000)


class Win(xbmcgui.WindowXMLDialog):
    there = False  # its controls are

    def onInit(self):
        self.there = True
        _home().setProperty(PROP, 'true')

    def onAction(self, action):
        global _logged
        aid = action.getId()
        if _logged < 30:
            _logged += 1
            xbmc.log('script.hades.ppi.ce: action %s, button %s' % (aid, hex(action.getButtonCode())), xbmc.LOGINFO)
        if aid in (ACTION_PREVIOUS_MENU, ACTION_NAV_BACK) or action.getButtonCode() in KEYS:
            self.close()
        elif aid in FORWARD:
            xbmc.executebuiltin(FORWARD[aid])
        else:
            super().onAction(action)


def close_current():
    if CURRENT is not None:
        try:
            CURRENT.close()
        except Exception:  # the window is already gone
            pass


def is_open():
    return bool(_home().getProperty(PROP))


def _aspect(home):
    # the row "Video aspect" is shown only when it differs from the displayed aspect ratio
    def num(label):
        try:
            return round(float(ceinfo.info(label).replace(',', '.')), 2)
        except ValueError:
            return None
    a, b = num('Player.Process(videodar)'), num('VideoPlayer.VideoAspect')
    _put(home, 'hppi.aspdiff', '1' if b is not None and a != b else '')


def _heights():
    # 0 (off), 2 or 4 height channels; the old on/off setting ('true') meant four
    v = WISH['heights']
    return {'2': 2, '4': 4, 'true': 4}.get(v, 0)


def _speakers(home):
    # hppi.spk is hades.audio.spk; for Atmos / DTS:X (objects, passthrough) the height channels are added, if the setting says so:
    # two (7.1.2 / 5.1.2: the front pair) or four (7.1.4 / 5.1.4)
    spk = VALUES.shown.get('hades.audio.spk', '')
    codec = ceinfo.info('VideoPlayer.AudioCodec')
    n = _heights()
    if spk and n and (codec in ('truehd_atmos', 'eac3_ddp_atmos') or codec.startswith('dtshd_ma_x')):
        for ch in ('TFL', 'TFR', 'TBL', 'TBR')[:n]:
            if ';%s;' % ch not in spk:
                spk = spk.rstrip(';') + ';%s;' % ch
    _put(home, 'hppi.spk', spk)
    _room(home, spk)


SET = {}  # the properties of this window that have a text, and which


def _put(home, name, value):
    if SET.get(name, '') != value:
        SET[name] = value
        if value:
            home.setProperty(name, value)
        else:
            home.clearProperty(name)


# the speakers that the room has pictures of (resources/media/room); SL and SR stand elsewhere when there is a pair behind
ROOM = ('FL', 'FLOC', 'FC', 'FROC', 'FR', 'LFE', 'SL5', 'SL7', 'SR5', 'SR7', 'BL', 'BC', 'BR', 'TFL', 'TFC', 'TFR', 'TC',
        'TSL', 'TSR', 'TBL', 'TBC', 'TBR', 'WL', 'WR')


def room(playing, declared):
    """(name of each picture -> 'on' or 'd', whether nobody is behind, how strong each light is)"""
    here = {s: 'd' for s in declared}
    here.update({s: 'on' for s in playing})
    four = 'SL' in here and 'BL' in here
    out = {}
    for s, state in here.items():
        if s in ('BL', 'BR') and not four:  # the only pair behind stands where 5.1 has it
            s = 'S' + s[1]
        if s in ('SL', 'SR'):
            s += '7' if four else '5'
        if s in ROOM and out.get(s) != 'on':
            out[s] = state
    n = sum(v == 'on' for v in out.values())
    return out, not four, 'FF' if n <= 3 else 'E6' if n <= 6 else 'BF' if n <= 8 else '8C'


def _room(home, spk):
    names = lambda text: [s for s in text.split(';') if s]
    get = VALUES.shown.get
    shown, five, light = room(names(spk), names(get('hades.audio.spkdecl', '')) + names(get('hades.audio.spkobj', '')))
    for s in ROOM:
        _put(home, 'hppi.room.' + s, shown.get(s, ''))
    _put(home, 'hppi.room.five', '1' if five else '')
    _put(home, 'hppi.room.light', light + 'FFFFFF')
    _put(home, 'hppi.room.set', _moving(shown))


# the speakers that resources/media/turn has the moving room of
TURNS = {'1.0': 'FC', '2.0': 'FL FR', '2.1': 'FL FR LFE', '5.0': 'FL FR FC SL5 SR5', '5.1': 'FL FR FC LFE SL5 SR5', '6.1': 'FL FR FC LFE SL5 SR5 BC',
         '7.1': 'FL FR FC LFE SL7 SR7 BL BR', '5.1.2': 'FL FR FC LFE SL5 SR5 TFL TFR', '5.1.4': 'FL FR FC LFE SL5 SR5 TFL TFR TBL TBR',
         '7.1.2': 'FL FR FC LFE SL7 SR7 BL BR TFL TFR', '7.1.4': 'FL FR FC LFE SL7 SR7 BL BR TFL TFR TBL TBR'}
# ('b': a pair behind is declared, and those at the side stand where 7.1 has them)
TURNS.update({k + 'b': TURNS[k].replace('SL5 SR5', 'SL7 SR7') for k in ('5.1', '5.1.2', '5.1.4')})
TURNS = {frozenset(v.split()): k for k, v in TURNS.items()}


def _moving(shown):
    """Which of the moving rooms is this one; '' where there is none (the room stands still then)."""
    if not WISH['moves']:
        return ''
    return TURNS.get(frozenset(s for s, state in shown.items() if state == 'on'), '')


class Moves:
    """The room turns when its page opens, its speakers come in one by one, and light goes over its floor.

    CoreELEC has nothing that draws it, as Hades does, so these are pictures of it: FIRST of the turn, then those that go
    round and round. Kodi does not tell how loud each speaker is: the light is the same whatever sounds.
    """
    RATE, FIRST, ROUND = 15, 75, 48
    NAMED = 0.35  # seconds: then the names come, and go along with the room (animations in the template, as long as the turn)
    PAGE = '5558'

    def __init__(self, w, path):
        self.w, self.folder = w, os.path.join(path, 'resources', 'media', 'turn')
        self.shown, self.at, self.last = None, 0.0, None
        self.looks, self.rests = 0, False

    @classmethod
    def frame(cls, seconds):
        k = int(seconds * cls.RATE)
        return k if k < cls.FIRST else cls.FIRST + (k - cls.FIRST) % cls.ROUND

    def step(self, home, now):
        """One look at it; how long until the next."""
        gone, self.last = now - self.last if self.last is not None else 0.0, now
        which = SET.get('hppi.room.set', '')
        if not which:
            self.at, self.shown = 0.0, None
            _put(home, 'hppi.room.film', '')
            return 0.2
        seen = home.getProperty('HadesPlayerInfoPage') == self.PAGE
        if not seen:
            self.at = 0.0
        elif self.at < self.FIRST / self.RATE or not self._paused():  # (it turns in a film that stands still too)
            self.at += max(0.0, min(gone, 0.25))  # (what took long is not jumped over)
        want = (which, self.frame(self.at))
        if want != self.shown:
            self.w.getControl(5990).setImage(os.path.join(self.folder, which, '%03d.jpg' % want[1]))
            self.shown = want
        _put(home, 'hppi.room.film', 'turn' if self.at < self.NAMED else 'on')
        return 1.0 / self.RATE if seen else 0.07

    def _paused(self):
        self.looks += 1
        if self.looks % 5 == 1:
            self.rests = xbmc.getCondVisibility('Player.Paused')
        return self.rests

    def run(self):
        mon, home = xbmc.Monitor(), _home()
        try:
            while CURRENT is self.w and not self.w.there:
                if mon.waitForAbort(0.02):
                    return
            while CURRENT is self.w:
                start = time.monotonic()
                wait = self.step(home, start)
                if mon.waitForAbort(max(0.01, wait - (time.monotonic() - start))):
                    return
        except Exception as e:  # the window is gone, or the picture cannot be set: the room that stands still
            if CURRENT is self.w:
                xbmc.log('script.hades.ppi.ce: the room: %r' % (e,), xbmc.LOGWARNING)
            _put(home, 'hppi.room.film', '')


def _languages(home):
    # CoreELEC gives the code of a language ("eng"): its name
    for name, label in (('hppi.audiolang', 'VideoPlayer.AudioLanguage'), ('hppi.sublang', 'VideoPlayer.SubtitlesLanguage')):
        code = ceinfo.info(label)
        text = '' if code == 'und' else code
        if text and len(code) <= 3:
            if code not in NAMES:
                try:
                    NAMES[code] = xbmc.convertLanguage(code, xbmc.ENGLISH_NAME) or code
                except Exception:  # a code that Kodi does not know
                    NAMES[code] = code
            text = NAMES[code]
        _put(home, name, text)


def _title(home):
    get = ceinfo.info
    show, title, year = get('VideoPlayer.TVShowTitle'), get('VideoPlayer.Title') or get('Player.Title') or get('Player.Filename'), get('VideoPlayer.Year')
    if show:
        s, e = get('VideoPlayer.Season'), get('VideoPlayer.Episode')
        under = ('%sx%s  ' % (s, e.zfill(2)) if s and e else '') + title
        head = show
    else:
        head, under = title + (' (%s)' % year if year and year not in title else ''), get('VideoPlayer.Genre')
    _put(home, 'hppi.title', head)
    _put(home, 'hppi.title.under', under)
    # the letters of the window are Latin, Greek and Cyrillic: for the others, the font of the skin
    _put(home, 'hppi.title.other', '1' if _other(head + under) else '')
    _put(home, 'hppi.time.other', '1' if _other(get('System.Time')) else '')  # ("\u0635" for AM, in Arabic)


def _other(text):
    return any(ord(c) > 0x058F and not 0x1E00 <= ord(c) <= 0x2BFF for c in text)


# what _title, _languages, _aspect and _speakers ask for, besides what the values do
LABELS = ['VideoPlayer.' + k for k in ('TVShowTitle', 'Title', 'Year', 'Season', 'Episode', 'Genre', 'AudioLanguage', 'SubtitlesLanguage', 'VideoAspect')] + [
    'Player.Title', 'Player.Filename', 'System.Time']


def refresh(home):
    """Everything that the window shows, read and worked out once."""
    with ask.of(ceinfo.LABELS + ceinfo.SLOW_LABELS + LABELS, ceinfo.CONDITIONS):
        VALUES.tick()
        _languages(home)
        _title(home)
        _aspect(home)
        _speakers(home)
    VARS.publish(home)


class Graph:
    """The graph of the brightness: a file of its own each time, because Kodi keeps a picture by its name."""

    def __init__(self):
        self.seen, self.file, self.n = '', '', 0
        # (not special://temp: Kodi shows no picture from there)
        self.folder = xbmcvfs.translatePath('special://profile/addon_data/%s/' % look.ID)
        os.makedirs(self.folder, exist_ok=True)
        for name in os.listdir(self.folder):  # of a window that ended badly
            if name.startswith('light_') and name.endswith('.png'):
                self._drop(os.path.join(self.folder, name))

    def show(self, home):
        text = home.getProperty(ceinfo.LIGHT)
        if text == self.seen:
            return
        self.seen = text
        old, self.file = self.file, ''
        try:
            d = json.loads(text) if text else None
            rows = graph.unpack(d['rows']) if d else None
            if rows and d['key'] == ceinfo.film_key(ceinfo.playing_file()):
                self.n += 1
                self.file = os.path.join(self.folder, 'light_%d_%d.png' % (int(time.time()), self.n))
                with open(self.file, 'wb') as f:
                    f.write(graph.png(rows[0], rows[1], d['step']))
                _put(home, 'hades.l1graph.peak', '%g' % d['peak'])
                _put(home, 'hades.l1graph.mean', '%g' % d['mean'])
        except (ValueError, KeyError, OSError) as e:
            self.file = ''
            xbmc.log('script.hades.ppi.ce: the graph: %r' % (e,), xbmc.LOGWARNING)
        _put(home, 'hades.l1graph', self.file)
        self._drop(old)

    def _drop(self, path):
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def clear(self, home):
        for name in ('hades.l1graph', 'hades.l1graph.peak', 'hades.l1graph.mean'):
            home.clearProperty(name)
        self._drop(self.file)
        self.file = self.seen = ''


def _watch(w):
    # the window goes when the video ends
    mon = xbmc.Monitor()
    while not mon.waitForAbort(0.05):
        if CURRENT is not w:
            return
        # (one question, because nearly always there is nothing)
        if not xbmc.getCondVisibility('Window.IsActive(seekbar) | !Player.HasVideo | !String.IsEmpty(Window(Home).Property(%s))' % CLOSE):
            continue
        if xbmc.getCondVisibility('Window.IsActive(seekbar)'):
            # the core opens it on left/right: it only goes away, nothing is seeked
            xbmc.executebuiltin('Dialog.Close(seekbar,true)')
        if _home().getProperty(CLOSE):
            close_current()
            return
        if not xbmc.getCondVisibility('Player.HasVideo'):
            close_current()
            return


def _mark(w):
    """The two bars of the speed, and the line in the graph of the brightness, to the pixel (Kodi has whole percents only)."""
    try:
        if w.there:
            for number, name in ((5992, 'hades.conn.arrivingbar'), (5993, 'hades.conn.takesbar')):
                w.getControl(number).setPercent(float(VALUES.shown.get(name) or 0))
        player = xbmc.Player()
        length = player.getTotalTime()
        if w.there and length > 0:
            w.getControl(5991).setPosition(18 + int(1024 * min(1.0, max(0.0, player.getTime() / length))), 34)
    except Exception:  # the video has ended, or the window has gone
        pass


def _values_loop(w, picture):
    mon = xbmc.Monitor()
    home = _home()
    n = 0
    while CURRENT is w:
        refresh(home)
        if n % 4 == 0:
            picture.show(home)
        _mark(w)
        n += 1
        if mon.waitForAbort(0.5):
            return


def show(path):
    global VARS, VALUES
    """Open the window and keep it until it is closed (blocks)."""
    global CURRENT
    if is_open():
        close_current()
        return
    if _home().getProperty(STARTING):
        return
    _home().setProperty(STARTING, 'true')
    xbmc.log('script.hades.ppi.ce: window opened', xbmc.LOGINFO)
    w, picture = None, Graph()
    SET.clear()
    # Every call of Kodi waits for the lock that all add-ons share: for so long at the most while this window is open (ask.py)
    patience = sys.getswitchinterval()
    try:
        sys.setswitchinterval(0.0005)
        skinfile.ready(path)
        _wishes()
        look.generate(path)
        _put(_home(), 'hppi.line', WISH['line'])
        VARS = hvars.Vars(look.includes_file(path))
        VALUES = ceinfo.Provider(_home())
        VALUES.lang = look.language()
        refresh(_home())
        picture.show(_home())
        w = Win('PlayerInfo.xml', path, 'Default', '1080i')
        CURRENT = w
        _home().setProperty(SHOW, 'true')
        threading.Thread(target=_watch, args=(w,), daemon=True).start()
        threading.Thread(target=Moves(w, path).run, daemon=True).start()
        threading.Thread(target=_values_loop, args=(w, picture), daemon=True).start()
        w.doModal()
    finally:
        CURRENT = None
        if VALUES is not None:
            VALUES.stop()
        if VARS is not None:
            VARS.clear(_home())
        picture.clear(_home())
        for name in [PROP, SHOW, STARTING, CLOSE] + [n for n, text in SET.items() if text] + ['hppi.line']:
            _home().clearProperty(name)
        sys.setswitchinterval(patience)
        del w
