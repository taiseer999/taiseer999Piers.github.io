"""What the buttons of the window do: the output of the video, its picture settings, the line on the screen, the report."""
import os
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

import ask
import ceinfo
import look

AML = 'coreelec.amlogic.'
LED, DISABLED = AML + 'dolbyvisionled', AML + 'disabledolbyvision'
CONVERT = [AML + k for k in ('dv2sdr', 'dv2hdr', 'hdr2sdr', 'hdr2dv', 'sdr2hdr', 'sdr2dv')]
ALL = CONVERT + [LED, DISABLED]
L = {'en': {'tvled': 'Dolby Vision, TV-led', 'playerled': 'Dolby Vision, player-led', 'dv2hdr': 'Converted to HDR10', 'dv2sdr': 'Converted to SDR',
            'hdr': 'HDR, as it is', 'hdr2dv': 'Converted to Dolby Vision', 'hdr2sdr': 'Converted to SDR', 'sdr': 'SDR, as it is',
            'sdr2dv': 'Converted to Dolby Vision', 'sdr2hdr': 'Converted to HDR10', 'dvoff': 'Dolby Vision is off', 'head': 'Output of %s videos',
            'done': 'Set. It applies from the next start of a video.', 'bad': 'Kodi did not take the setting.', 'off': ' (ends: %s)',
            'report': 'Playback report', 'saved': 'Saved as %s', 'on': 'On', 'no': 'Off'},
     'hu': {'tvled': 'Dolby Vision, a tévé vezérli', 'playerled': 'Dolby Vision, a lejátszó vezérli', 'dv2hdr': 'HDR10-re alakítva', 'dv2sdr': 'SDR-re alakítva',
            'hdr': 'HDR, ahogy van', 'hdr2dv': 'Dolby Visionre alakítva', 'hdr2sdr': 'SDR-re alakítva', 'sdr': 'SDR, ahogy van',
            'sdr2dv': 'Dolby Visionre alakítva', 'sdr2hdr': 'HDR10-re alakítva', 'dvoff': 'A Dolby Vision ki van kapcsolva', 'head': '%s videók kimenete',
            'done': 'Beállítva. A következő videóindítástól érvényes.', 'bad': 'A Kodi nem fogadta el a beállítást.', 'off': ' (megszűnik: %s)',
            'report': 'Lejátszási jelentés', 'saved': 'Mentve: %s', 'on': 'Be', 'no': 'Ki'}}


def words():
    return L.get(look.language(), L['en'])


def choices(kind, has):
    """[(name, {setting: value})] for a film of this kind: 'dv', 'hdr' or 'sdr'. has: the settings, None where there is none.

    Kodi lets only one conversion be on at a time (two into Dolby Vision can be together), so a choice turns off those that
    cannot stay beside it.
    """
    there = lambda *names: all(has.get(AML + n) is not None for n in names)
    off = lambda *keep: {k: False for k in CONVERT if has.get(k) and k[len(AML):] not in keep}
    into = ('sdr2dv', 'hdr2dv')
    out = []
    own = [k for k in CONVERT if k[len(AML):].startswith({'dv': 'dv2', 'hdr': 'hdr2', 'sdr': 'sdr2'}[kind])]
    if kind == 'dv' and there('dolbyvisionled'):
        for name, led in (('tvled', 0), ('playerled', 1)):
            out.append((name, dict({k: False for k in own if has.get(k)}, **{LED: led, DISABLED: False})))
    elif kind != 'dv':
        # (Dolby Vision/HDR to SDR is one setting of CoreELEC: it takes HDR films too)
        own = own + ([AML + 'dv2sdr'] if kind == 'hdr' else [])
        out.append((kind, {k: False for k in own if has.get(k)}))
    for name in {'dv': ('dv2hdr', 'dv2sdr'), 'hdr': ('hdr2dv', 'hdr2sdr'), 'sdr': ('sdr2dv', 'sdr2hdr')}[kind]:
        if there(name):
            new = off(name, *(into if name in into else ()))
            new[AML + name] = True
            if 'dv' in name and has.get(DISABLED):
                new[DISABLED] = False
            out.append((name, new))
    return out


def current(kind, has):
    """The name of the choice that the settings make now."""
    on = lambda n: bool(has.get(AML + n))
    off = on('disabledolbyvision')
    if kind == 'dv':
        if off:
            return 'dvoff'
        return 'dv2hdr' if on('dv2hdr') else 'dv2sdr' if on('dv2sdr') else 'playerled' if has.get(LED) == 1 else 'tvled'
    if kind == 'hdr':
        return 'hdr2dv' if on('hdr2dv') and not off else 'hdr2sdr' if on('hdr2sdr') or (on('dv2sdr') and not off) else 'hdr'
    return 'sdr2dv' if on('sdr2dv') and not off else 'sdr2hdr' if on('sdr2hdr') else 'sdr'


def kind_of(hdrtype):
    return 'dv' if hdrtype == 'dolbyvision' else 'hdr' if hdrtype else 'sdr'


def choice_text(hdrtype, has, lang='en'):
    """What the button says; '' on a system without these settings."""
    if has.get(LED) is None:
        return ''
    return L.get(lang, L['en'])[current(kind_of(hdrtype), has)]


def set_all(new):
    """Off first: a setting can be turned on only when those that exclude it are off. True if Kodi took them all."""
    order = sorted(new, key=lambda k: bool(new[k]) and k != LED)
    got = [ask.call([('Settings.SetSettingValue', {'setting': k, 'value': new[k]})])[0] for k in order]
    now = ceinfo.settings(order)
    return all(got) and all(now[k] == new[k] for k in order)


def choose():
    w = words()
    kind = kind_of(ceinfo.info('VideoPlayer.HdrType'))
    has = ceinfo.settings(ALL)
    if has.get(LED) is None:
        return
    name = current(kind, has)
    can = choices(kind, has)
    rows = []
    for n, new in can:
        # what else ends with it: the conversions of the other kinds of video
        other = [w[k[len(AML):]] for k in new if k in CONVERT and not new[k] and not k[len(AML):].startswith(kind + '2')]
        rows.append(w[n] + (w['off'] % ', '.join(other) if other else ''))
    at = next((i for i, c in enumerate(can) if c[0] == name), -1)
    n = xbmcgui.Dialog().select(w['head'] % {'dv': 'Dolby Vision', 'hdr': 'HDR', 'sdr': 'SDR'}[kind], rows, preselect=at)
    if n < 0 or n == at:
        return
    ok = set_all(can[n][1])
    xbmcgui.Dialog().notification('Hades PPI', w['done' if ok else 'bad'], xbmcgui.NOTIFICATION_INFO if ok else xbmcgui.NOTIFICATION_WARNING, 5000)


def leave(close, is_open, then):
    """The window goes first, then the one of Kodi comes."""
    mon = xbmc.Monitor()
    xbmcgui.Window(10000).setProperty(close, '1')
    for _ in range(40):
        if not is_open() or mon.waitForAbort(0.1):
            break
    xbmc.executebuiltin(then)


def line():
    """The line on the screen, on or off; the service shows it."""
    addon = xbmcaddon.Addon(look.ID)
    on = addon.getSetting('info_line') != 'true'
    addon.setSetting('info_line', 'true' if on else 'false')
    xbmcgui.Window(10000).setProperty('hppi.line', words()['on' if on else 'no'])


ROWS = (('Film', (('HDR', 'src.hdrtype'), ('Profile', 'dv.profile'), ('Layers', 'dv.layers'), ('Size', 'video.size'), ('Picture area', 'video.area'),
                  ('Colour', 'video.color'), ('Pixel format', 'video.pix'), ('Bitrate now, Mb/s', 'video.bitrate'), ('Bitrate of the file', 'video.avgbitrate'),
                  ('Mastering display', 'src.mastering'), ('MaxCLL / MaxFALL', 'src.cll'), ('Source', 'file.source'))),
        ('Output', (('Signal', 'out.signal'), ('Mode', 'out.mode'), ('Pixel format', 'out.pixelformat'), ('Depth', 'out.depth'), ('Choice', 'out.choice'))),
        ('Sound', (('Format', 'audio.format'), ('Way', 'audio.path'), ('Bitrate, kb/s', 'audio.bitrate'), ('Speakers', 'audio.spk'), ('Declared', 'audio.declpositions'))),
        ('TV', (('Name', 'out.display'), ('HDR', 'tv.hdr'), ('Dolby Vision', 'tv.dv'), ('Sound', 'tv.audio'), ('Features', 'tv.features'))),
        ('Playback', (('Connection', 'conn.state'), ('From', 'conn.from'), ('Speed now', 'conn.arriving'), ('Top speed', 'conn.fastest'), ('Lowest cache', 'conn.least'),
                      ('Waited for data', 'conn.out'), ('Dropped', 'ev.lost'), ('Dropped, total', 'play.dropped'), ('Note', 'sum.code'))),
        ('System', (('CoreELEC', 'sys.hades'), ('Kodi', 'sys.build'), ('Kernel', 'sys.kernel'), ('CPU, %', 'sys.cpu'), ('GPU, %', 'sys.gpu'), ('Memory, MB', 'sys.memory'))))


def report_text(values):
    out = []
    for head, rows in ROWS:
        got = [(name, values.get('hades.' + key, '')) for name, key in rows]
        got = [(n, v.strip(';').replace(';;', ' ') if key_is_list(v) else v) for n, v in got if v]
        if got:
            out += ['[%s]' % head] + ['%-20s %s' % (n + ':', v) for n, v in got] + ['']
    for i in range(1, 9):
        if values.get('hades.ev.%d.text' % i):
            out.append('%s  %s' % (values['hades.ev.%d.time' % i], values['hades.ev.%d.text' % i]))
    return '\n'.join(out).rstrip() + '\n'


def key_is_list(text):
    return text.startswith(';') and text.endswith(';')


def report():
    """What is known of the playback, without the title and the address: shown, and kept in a file."""
    w = words()

    class Nowhere:  # the window has its own: these are for the report only
        home = xbmcgui.Window(10000)
        getProperty = staticmethod(home.getProperty)
        setProperty = clearProperty = staticmethod(lambda *a: None)
    values = ceinfo.Provider(Nowhere)
    values.tick()
    xbmc.sleep(600)
    values.tick()
    text = report_text(values.shown)
    folder = xbmcvfs.translatePath('special://profile/addon_data/%s/' % look.ID)
    os.makedirs(folder, exist_ok=True)
    name = 'playback-report.txt'
    with open(os.path.join(folder, name), 'w', encoding='utf-8') as f:
        f.write(time.strftime('%Y-%m-%d %H:%M\n\n') + text)
    xbmcgui.Dialog().textviewer('%s (%s)' % (w['report'], w['saved'] % ('addon_data/%s/%s' % (look.ID, name))), text, usemono=True)


class Line:
    """The line on the screen while a film plays (service.py)."""
    FULL = 12005

    def __init__(self):
        self.label = self.window = None
        self.text = ''

    def show(self, seen):
        """seen: of Recorder; once a second."""
        if not seen or not xbmc.getCondVisibility('Window.IsVisible(fullscreenvideo)'):
            self.clear()
            return
        text = '  |  '.join(t for t in seen if t)
        if self.label is None:
            self.window = xbmcgui.Window(self.FULL)
            wide = self.window.getWidth() or 1920
            k = wide / 1920.0
            self.label = xbmcgui.ControlLabel(int(40 * k), int(12 * k), int(1200 * k), int(34 * k), '', font='font12', textColor='0xE6F7F6F2')
            self.window.addControl(self.label)
            self.label.setVisibleCondition('String.IsEmpty(Window(Home).Property(hades_ppi_window.open)) + !Window.IsVisible(videoosd)')
            self.text = ''
        if text != self.text:
            self.label.setLabel(text)
            self.text = text

    def clear(self):
        if self.label is not None:
            try:
                self.window.removeControl(self.label)
            except Exception:  # the window of the video has gone, and its controls with it
                pass
            self.label = self.window = None
