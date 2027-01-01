"""The values of the window on CoreELEC.

Upstream, the core of LibreELEC Hades publishes hades.* properties of the Home window and the panel only shows them.
CoreELEC has no such core, so this module works the same properties out from what CoreELEC 22 offers:
  - info labels of Kodi, with CoreELEC's own Player.Process(amlogic.*) and Player.Process(video.sidedata)
  - sysfs of the Amlogic kernel (HDMI transmitter, Dolby Vision, video decoder, GPU)
  - the EDID of the TV
A value that cannot be read stays empty, and the panel hides its row or says "not known": nothing is guessed.
"""
import base64
import glob
import hashlib
import json
import platform
import re
import threading
import time

import xbmc
import xbmcvfs

import ask
import edid
import filmwatch
import graph
import link
import output
from ask import label as info, yes

try:
    from sidedata import parse_sidedata  # script.module.sidedata (optional): the RPU and HDR10+ payloads
except Exception:  # not installed, or its native library does not load
    parse_sidedata = None

WATCH = 'hppi.watch'  # what the service has seen of this film since it began (JSON, see filmwatch.py)
LINK = 'hppi.link'  # how fast the film arrives (link.Link)
FOLDER = 'special://profile/addon_data/script.hades.ppi.ce/'
LIGHT = 'hppi.light'  # ... and its brightness, for the graph (JSON, see graph.py)
HDMI = '/sys/class/amhdmitx/amhdmitx0/'
MEDIA = '/sys/module/aml_media/parameters/'
VDEC = '/sys/class/vdec/vdec_status'
LEVELS = (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 254, 255)
# rows of the panel that light up for a moment when their value changes
FLASH = ('dv.l1', 'dv.l1pq', 'dv.l2', 'dv.l3', 'dv.l4', 'dv.l5', 'dv.l6', 'dv.l8', 'dv.l9', 'dv.l10', 'dv.l11',
         'dv.l254', 'dv.l255', 'dv.source', 'dv.state', 'src.cll', 'src.mastering', 'src.hdrtype', 'video.area',
         'video.size', 'out.mode', 'out.signal', 'out.cll', 'out.mastering', 'out.hdr10plus.average', 'audio.format')
NUM = re.compile(r'-?\d+(?:\.\d+)?')


def log(msg, level=xbmc.LOGINFO):
    xbmc.log('script.hades.ppi.ce: ' + msg, level)


def read(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read().strip('\x00 \r\n')
    except OSError:
        return ''


def number(text):
    m = NUM.search((text or '').replace(',', '.'))
    return float(m.group()) if m else None


def whole(text):
    """An integer written with the thousands separator of the region ("3,840")."""
    t = re.sub(r'\D', '', text or '')
    return int(t) if t else 0


def join(values, sep=' / '):
    values = [str(v) for v in values]
    return sep.join(values) if values and all(values) else ''


def lum(block, key):
    v = (block or {}).get(key)
    return edid.nits(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else ''


def num(block, key):
    v = (block or {}).get(key)
    if isinstance(v, bool) or v is None:
        return '' if v is None else str(int(v))
    return ('%g' % v) if isinstance(v, (int, float)) else str(v)


def settings(names):
    """The settings of Kodi of these names; None for one that it does not have."""
    got = ask.call([('Settings.GetSettingValue', {'setting': n}) for n in names])
    return {n: (g or {}).get('value') for n, g in zip(names, got)}


# ---------------------------------------------------------------- side data ---
def _b64(value):
    try:
        return base64.b64decode(value or '')
    except (ValueError, TypeError):
        return b''


def decode_sidedata(raw):
    """The JSON of Player.Process(video.sidedata) -> {flags, structure, config, rpu, hdr10plus, mdcv, cll}."""
    out = {'flags': [], 'structure': '', 'config': {}, 'rpu': {}, 'hdr10plus': {}, 'mdcv': {}, 'cll': {}}
    if not raw:
        return out
    try:
        js = json.loads(raw)
    except ValueError:
        return out
    if not isinstance(js, dict):
        return out
    out['flags'], out['structure'] = js.get('flags') or [], js.get('structure') or ''
    if parse_sidedata is not None:
        try:
            for k, v in (parse_sidedata(raw) or {}).items():
                if v:
                    out[k] = v
        except Exception as e:
            log('side data: %r' % (e,), xbmc.LOGWARNING)
    # the fixed-size payloads need no library
    c = _b64(js.get('dovi.config'))
    if not out['config'] and len(c) >= 5:
        out['config'] = {'profile': c[2] >> 1, 'level': (c[2] & 1) << 5 | c[3] >> 3, 'rpu_present': c[3] >> 2 & 1,
                         'el_present': c[3] >> 1 & 1, 'bl_present': c[3] & 1, 'compat_id': c[4] >> 4}
    m = _b64(js.get('mdcv'))
    if not out['mdcv'] and len(m) >= 24:
        prim = [int.from_bytes(m[i:i + 2], 'big') for i in range(0, 12, 2)]
        out['mdcv'] = {'max_luminance': int.from_bytes(m[16:20], 'big') / 10000.0,
                       'min_luminance': int.from_bytes(m[20:24], 'big') / 10000.0, 'gbr': prim}
    c = _b64(js.get('cll'))
    if not out['cll'] and len(c) >= 4:
        out['cll'] = {'max_cll': c[0] << 8 | c[1], 'max_fall': c[2] << 8 | c[3]}
    out['has_rpu'], out['has_hdr10plus'] = bool(js.get('dovi.rpu')), bool(js.get('hdr10plus'))
    return out


def primaries(mdcv):
    """p3 / bt2020 / bt709 / other of a mastering display."""
    name = (mdcv.get('primaries') or {}).get('name') if isinstance(mdcv.get('primaries'), dict) else ''
    if name:
        n = name.lower()
        return 'p3' if 'p3' in n else 'bt2020' if '2020' in n else 'bt709' if '709' in n else 'other'
    gbr = mdcv.get('gbr')
    if not gbr:
        return ''
    for key, ref in (('p3', (13250, 34500, 7500, 3000, 34000, 16000)), ('bt2020', (8500, 39850, 6550, 2300, 35400, 14600)),
                     ('bt709', (15000, 30000, 7500, 3000, 32000, 16500))):
        if all(abs(a - b) <= 100 for a, b in zip(gbr, ref)):
            return key
    return 'other'


# ---------------------------------------------------------------- HDMI output ---
def hdmi_config():
    """The "config" node of the transmitter as a dict of its lines, keys in lower case."""
    out = {}
    for line in read(HDMI + 'config').splitlines():
        k, sep, v = line.partition(':')
        if sep:
            out.setdefault(k.strip().lower(), v.strip())
    return out


def signal_of(eotf):
    e = eotf.upper()
    if not e or 'UNKNOWN' in e:
        return ''
    if e.startswith('DV') or 'DOLBY' in e:
        return 'dv'
    if 'HDR10+' in e or 'HDR10PLUS' in e:
        return 'hdr10plus'
    if 'HLG' in e:
        return 'hlg'
    if 'HDR10' in e or '2084' in e:
        return 'pq'
    return 'hdrgamma' if 'HDR' in e else 'sdr' if 'SDR' in e else ''


def mode_of(vic, label):
    """(text, refresh rate) from "93 3840x2160p24hz"; the exact rate (23.976) comes from Kodi's own label."""
    m = re.search(r'(\d+x\d+)([pi])(\d+)hz', vic, re.I)
    if not m:
        return '', None
    rate = float(m.group(3))
    shown = number(label.split(' ', 1)[1]) if ' ' in label else None
    if shown and 0.998 < shown / rate < 1.0005:
        rate = shown
    return '%s%s @ %g Hz' % (m.group(1), 'i' if m.group(2).lower() == 'i' else '', rate), rate


def rate_fits(out, fps):
    """Whether every picture is shown for the same time (a whole multiple of the frame rate)."""
    if not out or not fps:
        return True
    n = out / fps
    return n >= 0.99 and abs(n - round(n)) < 0.003 * max(1, round(n))


# ---------------------------------------------------------------- sound ---
CORE = (('truehd', 'truehd', 'audiooutput.truehdpassthrough', 8, 192), ('mlp', 'truehd', 'audiooutput.truehdpassthrough', 8, 192),
        ('eac3', 'eac3', 'audiooutput.eac3passthrough', 2, 192), ('ac3', 'ac3', 'audiooutput.ac3passthrough', 2, 48),
        ('dtshd_ma', 'dtshd_ma', 'audiooutput.dtshdpassthrough', 8, 192), ('dtshd', 'dtshd', 'audiooutput.dtshdpassthrough', 2, 192),
        ('dts', 'dts', 'audiooutput.dtspassthrough', 2, 48), ('dca', 'dts', 'audiooutput.dtspassthrough', 2, 48))
BY_COUNT = {1: ('FC',), 2: ('FL', 'FR'), 3: ('FL', 'FR', 'LFE'), 4: ('FL', 'FR', 'SL', 'SR'), 5: ('FL', 'FR', 'FC', 'SL', 'SR'),
            6: ('FL', 'FR', 'FC', 'LFE', 'SL', 'SR'), 7: ('FL', 'FR', 'FC', 'LFE', 'BC', 'SL', 'SR'),
            8: ('FL', 'FR', 'FC', 'LFE', 'SL', 'SR', 'BL', 'BR')}


def speakers(text):
    names = [s.strip() for s in re.split(r'[,\s]+', text) if s.strip()]
    return [n for n in names if re.fullmatch(r'[A-Z]{2,4}', n) and n not in ('RAW', 'UNKN')]


def speaker_property(names):
    return ''.join(';%s;' % n for n in names)


def playing_file():
    """The address that is really played: for a film of an add-on, not the plugin:// one."""
    try:
        return xbmc.Player().getPlayingFile() or ''
    except RuntimeError:  # nothing plays any more
        return ''


def ahead(length):
    """The seconds of the film that are in the cache before the place that is shown, or None. (The labels of Kodi have whole
    percents, and one of a film is more than a minute.)"""
    got = ask.call([('Player.GetProperties', {'playerid': 1, 'properties': ['percentage', 'cachepercentage']})])[0]
    try:
        more = got['cachepercentage'] - got['percentage']
    except (TypeError, KeyError):
        return None
    return more / 100.0 * length if more > 0 and length > 0 else None


def film_key(path):
    """Tells one film from another without putting its address on a property."""
    return hashlib.sha256(path.encode('utf-8', 'replace')).hexdigest()[:16] if path else ''


def drop_count():
    m = re.search(r'drop count\s*:\s*(\d+)', read(VDEC))
    return int(m.group(1)) if m else None


def tell_shape(shape, side, w, h):
    l5 = side['rpu'].get('l5') or {}
    shape.told([l5.get(k) for k in ('left', 'right', 'top', 'bottom')] if l5 else None, w, h,
               number(info('Player.Process(videodar)')) or 0.0)


class Recorder:
    """Follows the film from its start, once a second, whether the window is open or not (service.py)."""

    def __init__(self, home):
        self.home, self.watch, self.shown, self.ticks = home, None, '', 0
        self.light = None
        self.link, self.kept, self.brief = None, None, None

    def tick(self):
        if not yes('Player.HasVideo'):
            self.clear()
            return
        try:
            player = xbmc.Player()
            path, film = player.getPlayingFile(), player.getTime()
        except RuntimeError:  # it is starting or ending
            return
        key, now = film_key(path), time.monotonic()
        if self.watch is None or self.watch.key != key:
            self.watch, self.ticks = filmwatch.Watch(key), 0
            self.light = graph.Light()
            self.home.clearProperty(LIGHT)
            self.home.clearProperty(LINK)
            self.link, self.kept, self.brief, self.sent = link.Link(), None, None, ''
            self.far = link.remote(path) or link.remote(info('Player.FilenameAndPath'))
        w = self.watch
        waiting = yes('Player.Caching') and not yes('Player.Seeking')
        steady = not yes(
            'Player.Paused | Player.Caching | Player.Seeking | Player.Forwarding | Player.Rewinding')
        w.ledger.take(now, film, steady, waiting, drop_count(), signal_of(hdmi_config().get('eotf', '')))
        if self.ticks % 2 == 0:  # a shape has to stay for eight seconds: every other second is enough
            raw = info('Player.Process(video.sidedata)')
            if raw:
                side = decode_sidedata(raw)
                if side['rpu'].get('l1'):
                    self.light.take(film, player.getTotalTime(), side['rpu']['l1'])
                tell_shape(w.shape, side, whole(info('Player.Process(videowidth)')),
                           whole(info('Player.Process(videoheight)')))
                w.shapes.take(now, film, w.shape.ratio)
        level = number(info('Player.CacheLevel'))
        if self.far:
            self.link.take(now, link.received(read('/proc/net/dev')), film, level, not steady, ahead(player.getTotalTime()))
            text = json.dumps(dict(self.link.report(), key=key))
            if self.ticks % 2 and text != self.sent:
                self.sent = text
                self.home.setProperty(LINK, text)
        if self.ticks == 5:  # (its title is there by now) what an earlier evening has seen of it
            self.kept = graph.Kept(xbmcvfs.translatePath(FOLDER), info, player.getTotalTime())
            self.kept.load(self.light)
        elif self.kept is not None and self.ticks % 60 == 0:
            self.kept.save(self.light)
        rate = number(info('Player.Process(videolivebitrate)').replace(',', '').replace(' ', ''))
        self.brief = (filmwatch.OUTPUT.get(signal_of(hdmi_config().get('eotf', '')), ''), '%.1f Mb/s' % (rate / 1000) if rate else '',
                      'dropped %d' % w.ledger.lost, 'cache %d%%' % level if level is not None and self.far else '')
        if self.ticks % 10 == 4:
            seen = self.light.report()
            if seen:
                self.home.setProperty(LIGHT, json.dumps(dict(seen, key=key)))
        self.ticks += 1
        text = json.dumps(w.report())
        if text != self.shown:
            self.shown = text
            self.home.setProperty(WATCH, text)

    def clear(self):
        if self.watch is not None or self.shown:
            if self.kept is not None:
                self.kept.save(self.light)
            self.brief = self.kept = None
            self.home.clearProperty(LINK)
            self.watch, self.light, self.shown = None, None, ''
            self.home.clearProperty(WATCH)
            self.home.clearProperty(LIGHT)


# what a look at everything asks Kodi for (ask.of: all at once; what is missing here is only slower)
LABELS = ['Player.Process(%s)' % k for k in (
    'video.sidedata', 'videowidth', 'videoheight', 'videolivebitrate', 'videofps', 'videodar', 'amlogic.displaymode', 'audiosamplerate',
    'audiobitspersample', 'audiolivebitrate', 'audiochannelssink', 'audiochannels')] + [
    'Player.FilenameAndPath', 'Player.CacheLevel', 'VideoPlayer.VideoBitrate', 'Player.Progress', 'Player.ProgressCache', 'VideoPlayer.HdrType', 'VideoPlayer.HdrDetail', 'VideoPlayer.AudioCodec', 'VideoPlayer.AudioChannels',
    'VideoPlayer.VideoCodec']
SLOW_LABELS = ['System.CpuUsage', 'System.Memory(used.percent)', 'System.Memory(used)', 'System.Memory(total)', 'System.BuildVersion', 'System.linuxver']
MOVING = 'Player.Paused | Player.Caching | Player.Seeking | Player.Forwarding | Player.Rewinding'
CONDITIONS = ['Player.HasVideo', 'Player.Process(videohwdecoder)', 'Player.Passthrough', MOVING]


VIEWS = {'normal': 'Normal', 'zoom': 'Zoom', 'stretch4x3': '4:3', 'widezoom': 'Wide zoom', 'stretch16x9': '16:9', 'original': '1:1',
         'stretch16x9nonlin': '16:9 (nonlinear)', 'zoom120width': 'Zoom 120%', 'zoom110width': 'Zoom 110%'}
VERDICT = ({'plenty': 'More than enough', 'enough': 'Enough', 'tight': 'Barely enough', 'short': 'Not enough'},
           {'plenty': 'Bőven elég', 'enough': 'Elég', 'tight': 'Éppen elég', 'short': 'Nem elég'})


class Provider:
    """Works the properties out and puts them on the Home window; tick() is called about twice a second."""

    def __init__(self, home):
        self.home, self.shown = home, {}
        self.lock = threading.Lock()
        self.side_raw, self.side = None, decode_sidedata('')
        self.slow, self.slow_at = {}, 0.0
        self.edid_raw, self.tv = None, {}
        self.path, self.average = '', ''
        self.file, self.key, self.shape, self.lang = '', '', filmwatch.Shape(), 'en'
        self.least = None
        self.drops, self.unsteady = [], 0.0
        self.source_dm = {}
        self.failed = set()

    # ------------------------------------------------------------ publishing
    def tick(self):
        """Read everything once and publish the differences. Never raises."""
        due = time.monotonic() - self.slow_at > 3.0
        with self.lock, ask.of(LABELS + (SLOW_LABELS if due else []), CONDITIONS):
            if self.stopped:
                return
            now, props = time.monotonic(), {}
            path = info('Player.FilenameAndPath')
            if path != self.path:
                self._new_title(path)
            played = playing_file()
            if played != self.file:  # an add-on can go to the next file under the same address
                self.file, self.key, self.shape = played, film_key(played), filmwatch.Shape()
            if now - self.slow_at > 3.0:
                self.slow_at = now
                self.slow = self._collect(self._system, self._display, self._settings)
            props.update({k: v for k, v in self.slow.items() if not k.startswith('_')})
            for part in (self._video, self._output, self._dolby, self._colour, self._sound, self._playback, self._film, self._summary):
                try:
                    part(props)
                except Exception as e:  # one unreadable source must not empty the panel
                    if part.__name__ not in self.failed:
                        self.failed.add(part.__name__)
                        log('%s: %r' % (part.__name__, e), xbmc.LOGWARNING)
            self._publish(props)

    def _collect(self, *parts):
        out = {}
        for part in parts:
            try:
                part(out)
            except Exception as e:
                if part.__name__ not in self.failed:
                    self.failed.add(part.__name__)
                    log('%s: %r' % (part.__name__, e), xbmc.LOGWARNING)
        return out

    def _publish(self, props):
        new = {'hades.' + k: str(v) for k, v in props.items() if v not in ('', None)}
        for k in FLASH:
            name = 'hades.' + k
            if name in self.shown and new.get(name, '') and new[name] != self.shown[name]:
                new['hades.f.' + k] = '1'
        for k in set(self.shown) - set(new):
            self.home.clearProperty(k)
        for k, v in new.items():
            if self.shown.get(k) != v:
                self.home.setProperty(k, v)
        self.shown = new

    def clear(self):
        with self.lock:
            for k in self.shown:
                self.home.clearProperty(k)
            self.shown = {}

    def stop(self):
        """Clear, and publish nothing any more (a tick may be under way in its thread)."""
        self.stopped = True
        self.clear()

    def _new_title(self, path):
        self.path, self.average, self.least = path, '', None
        self.file, self.shape = '', filmwatch.Shape()
        self.drops, self.unsteady, self.source_dm = [], time.monotonic(), {}
        # an average needs the size of the file: asked once, off this thread (a share may answer slowly)
        if path and re.match(r'(?:/|nfs://|smb://)', path):
            threading.Thread(target=self._measure, args=(path,), daemon=True).start()

    def _measure(self, path):
        try:
            f = xbmcvfs.File(path)
            try:
                size = f.size()
            finally:
                f.close()
            for _ in range(20):
                length = xbmc.Player().getTotalTime()
                if length > 0:
                    break
                xbmc.sleep(250)
            if size > 0 and length > 0 and path == self.path:
                self.average = '%.1f Mb/s' % (size * 8 / length / 1e6)
        except Exception:  # playback ended meanwhile
            pass

    # ------------------------------------------------------------ every few seconds
    def _system(self, p):
        loads = [float(v) for v in re.findall(r'#\d+:\s*([\d.]+)%', info('System.CpuUsage'))]
        if loads:
            p['sys.cpu'] = round(sum(loads) / len(loads))
        pct, used, total = (number(info('System.Memory(%s)' % k)) for k in ('used.percent', 'used', 'total'))
        if pct is not None:
            p['sys.memorypct'] = round(pct)
        if used and total:
            p['sys.memory'] = '%d / %d' % (used, total)
        rel = dict(re.findall(r'^(\w+)="?([^"\n]*)', read('/etc/os-release'), re.M))
        # (the row says CoreELEC already; of a revision the first letters are enough)
        p['sys.hades'] = re.sub(r'^CoreELEC\b(?: \([^)]*\))?:? *', '', rel.get('PRETTY_NAME', '')) or rel.get('VERSION', '')
        p['sys.build'] = re.sub(r'(Git:[0-9a-f]{10})[0-9a-f]+', r'\1', info('System.BuildVersion'))
        p['sys.kernel'] = info('System.linuxver') or platform.release()
        load, temp = number(read('/sys/class/mpgpu/utilization')), ''
        for z in glob.glob('/sys/class/thermal/thermal_zone*'):
            if 'gpu' in read(z + '/type').lower():
                t = number(read(z + '/temp'))
                temp = '%d\u00b0C' % (t / 1000) if t else ''
        if load is not None and 0 <= load <= 100:
            p['sys.gpu'], p['sys.gpuread'] = int(load), '1'
        if temp:
            p['sys.gputemp'], p['sys.gpuread'] = temp, '1'

    def _display(self, p):
        raw = re.sub(r'\s', '', read(HDMI + 'rawedid'))
        if raw != self.edid_raw:
            self.edid_raw = raw
            try:
                self.tv = edid.parse(bytes.fromhex(raw))
            except (ValueError, IndexError):
                self.tv = {}
        tv = self.tv
        if not tv:
            return
        p['out.display'] = tv['name']
        p['tv.hdr'] = ', '.join(tv['hdr']) or 'none'
        p['tv.dv'], p['tv.dvversion'] = tv['dv'], tv.get('dvversion', '')
        for k in ('hdrpeak', 'dvpeak', 'dvblack'):
            p['tv.' + k] = edid.nits(tv.get(k))
        p['tv.features'] = ', '.join(tv['features']) or 'none'
        p['tv.audio'] = tv['audio'] or 'none'
        if tv['frl'] in edid.FRL:
            p['tv.frl'], (p['tv.frllanes'], p['tv.frlgbps']) = 'frl', edid.FRL[tv['frl']]
        else:
            p['tv.frl'], p['tv.tmdsmhz'] = 'tmds', tv.get('tmds', '')
        p['tv.vrrmin'], p['tv.vrrmax'] = tv['vrrmin'], tv.get('vrrmax', '')
        if tv.get('address'):
            p['tv.address'] = tv['address']
            p['tv.path'] = 'direct' if tv['address'].endswith('.0.0.0') else 'through'
        p['dv.display'] = {'std': 'standard', 'stdll': 'standard', 'll': 'lowlatency', 'unread': 'invalid'}.get(tv['dv'], 'none')
        p['audio.spkdecl'] = speaker_property(tv['speakers'])
        p['audio.decl'] = p['audio.declpositions'] = ' '.join(tv['speakers'])
        p['audio.declby'] = tv['name'] if tv['speakers'] else ''

    def _settings(self, p):
        names = {c[2] for c in CORE}
        got = settings(['audiooutput.passthrough', 'videoplayer.usedisplayasclock', 'videoplayer.adjustrefreshrate'] + sorted(names))
        p['_passthrough'], p['_sync'] = got['audiooutput.passthrough'], got['videoplayer.usedisplayasclock']
        p['_adjust'] = got['videoplayer.adjustrefreshrate']
        p.update({'_' + n: got[n] for n in names})
        has = settings(output.ALL)
        p['_out'] = has
        view = (ask.call([('Player.GetViewMode', {})])[0] or {}).get('viewmode', '')
        p['video.upscalerscope'] = 'Picture settings' if self.lang != 'hu' else 'Képbeállítások'
        p['video.upscaler'] = VIEWS.get(view, view) or '...'
        p['_dvenable'] = read(MEDIA + 'dolby_vision_enable')
        p['_dvpolicy'] = read(MEDIA + 'dolby_vision_policy')

    # ------------------------------------------------------------ every tick
    def _video(self, p):
        raw = info('Player.Process(video.sidedata)')
        if raw != self.side_raw:
            self.side_raw, self.side = raw, decode_sidedata(raw)
        s = self.side
        w, h = whole(info('Player.Process(videowidth)')), whole(info('Player.Process(videoheight)'))
        if w and h:
            p['video.size'] = '%dx%d' % (w, h)
        seen = self._watched()
        self.shape.tells = self.shape.tells or bool(seen and seen['tells'])
        tell_shape(self.shape, s, w, h)
        if self.shape.ratio:
            p['video.area'], p['video.areafrom'] = self.shape.text(), 'film'
        rate = number(info('Player.Process(videolivebitrate)'))
        if rate:
            p['video.bitrate'] = '%.1f' % rate
        kbit = whole(info('VideoPlayer.VideoBitrate'))  # what the file says of its picture, or the size by the length
        self.takes = kbit / 1000.0 if kbit > 100 else number(self.average)
        p['video.avgbitrate'] = '%.1f' % self.takes if self.takes else ''
        if yes('Player.HasVideo'):
            hw = yes('Player.Process(videohwdecoder)')
            p['video.decoding'] = 'hw' if hw else 'sw'
            p['video.api'] = 'Amlogic' if hw else ''
        kind = info('VideoPlayer.HdrType')
        if s['hdr10plus'] or s.get('has_hdr10plus'):
            p['video.hdr10plus'] = 'yes'
            if kind != 'dolbyvision':
                kind = 'hdr10plus'
        elif not kind and (s['mdcv'] or s['cll']):
            kind = 'hdr10'
        if (s['config'] or s.get('has_rpu')) and kind != 'dolbyvision':
            kind = 'dolbyvision'
        p['src.hdrtype'] = kind
        p['src.mastering'] = join((lum(s['mdcv'], 'min_luminance'), lum(s['mdcv'], 'max_luminance')), ' / ')
        if s['cll']:
            cll, fall = s['cll'].get('max_cll'), s['cll'].get('max_fall')
            p['src.cll'] = '%s / %s nits' % (cll, fall) if cll or fall else 'none'
        elif kind in ('hdr10', 'hdr10plus'):
            p['src.cll'] = 'none'

    def _output(self, p):
        c = hdmi_config()
        eotf = c.get('eotf', '')
        p['out.signal'] = sig = signal_of(eotf)
        p['out.eotf'] = sig if sig in ('pq', 'hlg', 'sdr', 'hdrgamma') else 'pq' if sig == 'hdr10plus' else ''
        text, self.rate = mode_of(c.get('vic', ''), info('Player.Process(amlogic.displaymode)'))
        p['out.mode'] = p['out.modeplain'] = p['out.mode3d'] = text
        space = c.get('colourspace', '').upper()
        p['out.pixelformat'] = {'RGB': 'rgb', 'YUV444': '444', 'YUV422': '422', 'YUV420': '420'}.get(space, '')
        fmt = {'rgb': 'RGB', '444': 'YCbCr 4:4:4', '422': 'YCbCr 4:2:2', '420': 'YCbCr 4:2:0'}.get(p['out.pixelformat'], '')
        p['out.linkformat'] = fmt
        depth = number(c.get('colour depth'))
        if sig == 'dv':
            p['out.depthkind'] = 'dv'
        elif depth:
            p['out.depth'], p['out.depthkind'] = int(depth), 'link' if fmt else 'reported'
        col = c.get('colourimetry', '')
        if col and col.lower() not in ('unknown', 'default'):
            p['out.colour'] = col
            if '2020' in col:
                p['out.colorspace'] = 'BT2020_RGB' if fmt == 'RGB' else 'BT2020_YCC'
        if c:
            p['out.connector'], p['out.driver'], p['out.plane'] = 'HDMI', 'Amlogic hdmitx', 'video'
            m = re.search(r'FRL_(\d+)G(\d)L', read(HDMI + 'frl_rate'))
            if m:
                p['out.link'], p['out.frlgbps'], p['out.frllanes'] = 'frl', m.group(1), m.group(2)
            else:
                p['out.link'] = 'tmds'
        kind, s = p.get('src.hdrtype'), self.side
        if (sig, kind) in (('pq', 'hdr10'), ('pq', 'hdr10plus'), ('hdr10plus', 'hdr10plus')):
            # HDR10 goes out as it is: the static metadata of the stream is what the driver sends
            p['out.cll'], p['out.mastering'], p['out.primaries'] = p.get('src.cll'), p.get('src.mastering'), primaries(s['mdcv'])
        if sig == 'hdr10plus' and s['hdr10plus']:
            h = s['hdr10plus']
            p['out.hdr10plus'] = 'yes'
            p['out.hdr10plus.average'] = lum(h, 'average_maxrgb')
            p['out.hdr10plus.p99'] = next((lum(d, 'nits') for d in h.get('distribution') or [] if d.get('percentage') == 99), '')
            p['out.hdr10plus.target'] = lum(h, 'targeted_system_display_maximum_luminance') or '0'
            p['out.hdr10plus.anchors'] = len(h.get('bezier_anchors') or [])

    def _dolby(self, p):
        s, sig = self.side, p.get('out.signal', '')
        if sig == 'dv':
            ll = 'LL' in hdmi_config().get('eotf', '').upper()
            p['dv.transport'], p['dv.signal'] = ('lowlatency', '') if ll else ('tvled', '')
        if p.get('src.hdrtype') != 'dolbyvision':
            return
        p['dv.state'] = {'dv': 'native', 'pq': 'hdr10', 'hdr10plus': 'hdr10', 'sdr': 'sdr'}.get(sig, '')
        if sig and sig != 'dv':
            tv = self.tv.get('dv') if self.tv else None
            p['dv.reason'] = ('nodv' if tv == '' else 'settings' if self.slow.get('_dvenable') in ('N', '0')
                              else 'choice' if self.slow.get('_dvpolicy') == '2' else '')
        rpu, cfg = s['rpu'], s['config']
        el = str((rpu.get('header') or {}).get('el_type') or '').upper()
        if el == 'FEL':
            p['dv.layers'] = 'FELGAP' if 'converted' in s['flags'] else 'FEL'
        elif el == 'MEL':
            p['dv.layers'] = 'MEL'
        elif cfg and not cfg.get('el_present'):
            p['dv.layers'] = 'BL'
        if not rpu:
            return
        if rpu.get('cm_version'):
            p['dv.cm'] = 'CM v%s' % rpu['cm_version']
        # only frames with the uncompressed data carry the source display: held for the title
        self.source_dm = rpu.get('source') or self.source_dm
        src = self.source_dm
        p['dv.sourcepeak'], p['dv.sourceblack'] = lum(src, 'max_nits'), lum(src, 'min_nits')
        p['dv.source'] = join((p['dv.sourceblack'], p['dv.sourcepeak']), ' / ')
        l1 = rpu.get('l1') or {}
        lo, avg, hi = (lum(l1, k) for k in ('min_nits', 'avg_nits', 'max_nits'))
        p['dv.l1'], p['dv.l1black'], p['dv.l1average'], p['dv.l1peak'] = join((lo, avg, hi)), lo, avg, hi
        p['dv.l1pq'] = join(num(l1, k) for k in ('min_pq', 'avg_pq', 'max_pq'))
        l3, l4, l6 = (rpu.get(k) or {} for k in ('l3', 'l4', 'l6'))
        p['dv.l3'] = join(num(l3, k) for k in ('min_pq_offset', 'avg_pq_offset', 'max_pq_offset'))
        p['dv.l4'] = join(num(l4, k) for k in ('anchor_pq', 'anchor_power'))
        if rpu.get('l5'):
            p['dv.l5'] = join((num(rpu['l5'], k) for k in ('left', 'right', 'top', 'bottom')), ', ')
        if l6:
            p['dv.l6'] = '%s nits' % join(num(l6, k) for k in ('max_cll', 'max_fall')) if l6.get('max_cll') or l6.get('max_fall') else 'none'
        l2, l8, l10 = (rpu.get(k) or [] for k in ('l2', 'l8', 'l10'))
        p['dv.l2'] = len(l2)
        p['dv.l2targets'] = join(dict.fromkeys(lum(t, 'nits') for t in l2 if lum(t, 'nits')), ', ')
        p['dv.l8'] = join(dict.fromkeys(num(t, 'target_display_index') or lum(t, 'nits') for t in l8), ', ')
        l9, l11 = rpu.get('l9') or {}, rpu.get('l11') or {}
        p['dv.l9'] = l9.get('name') or num(l9, 'index')
        p['dv.l10'] = join(('%s: %s' % (num(t, 'target_display_index'), lum(t, 'nits')) for t in l10), ', ')
        if l11:
            p['dv.l11'] = ' / '.join(str(l11.get(a) or num(l11, b) or '-') for a, b in (
                ('content_type_name', 'content_type'), ('whitepoint_name', 'whitepoint'), ('', 'reference_mode')))
        p['dv.l254'] = join(num(rpu.get('l254'), k) for k in ('dm_mode', 'dm_version_index'))
        p['dv.l255'] = join(num(rpu.get('l255'), k) for k in ('dm_run_mode', 'dm_run_version'))
        there = [n for n in LEVELS if rpu.get('l%d' % n)]
        if there:
            p['dv.lvhead'], p['dv.lvfile'] = '1', ', '.join('L%d' % n for n in there)
            for n in LEVELS:
                p['dv.lvfile.%d' % n] = 'L%d' % n if n in there else '-'
            p['dv.blocks'] = p['dv.lvfile'] + (' (%s)' % p['dv.cm'] if p.get('dv.cm') else '')

    def _colour(self, p):
        """What each kind of HDR is by definition: CoreELEC does not tell the colours of the film."""
        kind, codec = p.get('src.hdrtype') or '', info('VideoPlayer.VideoCodec').lower()
        p['out.choice'] = output.choice_text(info('VideoPlayer.HdrType'), self.slow.get('_out') or {}, self.lang)
        p['dv.profile'] = info('VideoPlayer.HdrDetail') if kind == 'dolbyvision' else ''
        if p['dv.profile'].startswith('5') or kind == 'dolbyvision' and self.side['config'].get('profile') == 5:
            p['video.color'], p['video.colorkind'] = 'IPT-PQ-c2', 'iptpqc2'
        elif kind:
            p['video.color'], p['video.matrix'] = 'BT.2020, HLG' if kind == 'hlg' else 'BT.2020, PQ', 'BT.2020 NCL'
        if kind and re.match('hevc|hvc1|hev1|dvh|av1|av01|vp9|h265', codec):  # all that HDR comes in
            p['video.pix'] = '4:2:0, 10-bit'

    def _sound(self, p):
        codec = info('VideoPlayer.AudioCodec').lower()
        if not codec:
            return
        raw = yes('Player.Passthrough')
        rate, bits = whole(info('Player.Process(audiosamplerate)')), whole(info('Player.Process(audiobitspersample)'))
        khz = '%g' % (rate / 1000.0) if rate else ''
        p['audio.srcrate'], p['audio.srcbits'] = khz, bits or ''
        live = number(re.sub(r'(?<=\d)[.,\s](?=\d{3}\b)', '', info('Player.Process(audiolivebitrate)')))
        p['audio.bitrate'] = int(live) if live else ''
        core = next((c for c in CORE if codec.startswith(c[0])), None)
        if raw:
            fmt, ch, link = (core[1], core[3], core[4]) if core else (codec, 2, khz)
            if fmt.startswith('dtshd') and self.slow.get('_audiooutput.dtshdpassthrough') is False:
                fmt, ch, link = 'dts', 2, 48  # only the core of DTS-HD goes out
            p['audio.path'], p['audio.format'], p['audio.channels'], p['audio.rate'] = 'bitstream', fmt, ch, link
        else:
            p['audio.path'], p['audio.rate'] = 'pcm', khz
            sink = speakers(info('Player.Process(audiochannelssink)'))
            p['audio.channels'] = len(sink) or ''
            p['audio.sent'] = ' '.join(sink)
            if core:
                p['audio.why'] = ('syncdisplay' if self.slow.get('_sync') is True else
                                  'passthroughoff' if self.slow.get('_passthrough') is False else
                                  'codecoff' if self.slow.get('_' + core[2]) is False else '')
        names = speakers(info('Player.Process(audiochannels)'))
        if not names:
            names = BY_COUNT.get(whole(info('VideoPlayer.AudioChannels')), ())
            p['audio.spkfrom'] = 'count' if names else ''
        p['audio.spk'] = speaker_property(names)

    def _playback(self, p):
        now = time.monotonic()
        if yes(MOVING):
            self.unsteady = now
        total = drop_count()
        if total is not None:
            p['play.dropped'] = p['ev.lost'] = total
            self._last_ten(p, now, total)
            # what is lost right after a start or a jump is normal and not counted in the note
            if now - self.unsteady < 5 or (self.drops and total < self.drops[-1][1]):
                self.drops = []
            self.drops = [d for d in self.drops if now - d[0] <= 30] + [(now, total)]
            self.lost = total - self.drops[0][1]
        else:
            self.lost = 0
        m = re.match(r'([a-z][a-z0-9+.\-]*)://', self.path, re.I)
        kind = m.group(1).lower() if m else ''
        p['conn.from'] = ('' if not self.path else {
            '': 'Local file', 'nfs': 'NFS share', 'smb': 'SMB share', 'http': 'Internet stream', 'https': 'Internet stream',
            'plugin': 'Add-on', 'bluray': 'Blu-ray', 'dav': 'WebDAV', 'davs': 'WebDAV', 'pvr': 'Live TV'}.get(kind, kind.upper()))
        if kind in ('http', 'https', 'dav', 'davs', 'plugin', 'nfs', 'smb'):
            try:
                total, seen = xbmc.Player().getTotalTime(), number(info('Player.Progress'))
            except RuntimeError:
                total, seen = 0, None
            cached = number(info('Player.ProgressCache'))
            if total > 0 and seen is not None and cached and cached > seen:
                ahead = (cached - seen) / 100.0 * total
                self.least = ahead if self.least is None else min(self.least, ahead)
                p['conn.ahead'], p['conn.least'] = ('%d:%02d' % divmod(int(v), 60) for v in (ahead, self.least))
        self._arrives(p)
        needs = [] if p.get('conn.arriving') else [t for t in (self.average and self.average + ' on average',
                             p.get('video.bitrate') and p['video.bitrate'] + ' Mb/s now') if t]
        p['conn.takes'] = p.get('conn.takes') or ' / '.join(needs)

    def _arrives(self, p):
        """How fast the film comes, and whether that is enough."""
        try:
            seen = json.loads(self.home.getProperty(LINK) or 'null')
        except ValueError:
            return
        if not seen or seen['key'] != self.key:
            return
        need, now, top = self.takes, seen['now'], seen['top']
        code = link.verdict(need, now, top, number(info('Player.CacheLevel')))
        p['conn.state'] = VERDICT[self.lang == 'hu'].get(code, '')
        p['conn.code'] = code if code in ('tight', 'short') else ''
        if top:
            p['conn.fastest'] = '%.1f Mb/s' % top
            p['conn.arriving'] = '%.1f Mb/s' % now
        if need:
            p['conn.takes'] = '%.1f Mb/s' % need
            most = max(now, need)
            p['conn.arrivingbar'], p['conn.takesbar'] = round(100 * now / most), round(100 * need / most)
        if seen['least'] is not None:
            p['conn.least'] = ('%s / %s' if self.lang == 'hu' else '%s at %s') % (filmwatch.clock(seen['least']), filmwatch.clock(seen['at']))
        else:
            p.pop('conn.least', None)
        if seen.get('ahead') is not None:
            p['conn.ahead'] = filmwatch.clock(seen['ahead'])

    def _last_ten(self, p, now, dropped):
        """Pictures decoded and lost in the last ten seconds, where the driver counts both."""
        m = re.search(r'frame count\s*:\s*(\d+)', read(VDEC))
        fps = number(info('Player.Process(videofps)'))
        if not m or dropped is None or not fps:
            self.frames = ()
            return
        seen = (now, int(m.group(1)), dropped)
        old = [f for f in self.frames if now - f[0] <= 10.1]
        if old and (seen[1] < old[-1][1] or dropped < old[-1][2] or now - self.unsteady < 1):
            old = []
        self.frames = tuple(old) + (seen,)
        first = self.frames[0]
        passed, count = now - first[0], seen[1] - first[1]
        # (a driver that counts something else is not believed)
        if passed >= 9 and 0.8 <= count / (passed * fps) <= 1.2:
            p['dv.shown'], p['dv.notshown'] = count, dropped - first[2]

    def _watched(self):
        """What the service has seen of this film, or None."""
        try:
            seen = json.loads(self.home.getProperty(WATCH) or 'null')
        except ValueError:
            return None
        return seen if seen and seen['key'] == self.key else None

    def _film(self, p):
        """Where the file comes from, and what happened since the film began."""
        if not yes('Player.HasVideo'):
            return
        source = filmwatch.origin(self.file, whole(info('Player.Process(videowidth)')),
                                  whole(info('Player.Process(videoheight)')), info('VideoPlayer.VideoCodec').lower())
        if source.endswith(' disc'):
            source = filmwatch.TEXT[self.lang]['disc'] % source[:-5]
        p['file.source'] = source
        seen = self._watched()
        if seen:
            p.update(filmwatch.properties(seen, self.lang, 'play.dropped' in p))

    def _summary(self, p):
        """The line at the top: what goes out, and whether anything is worth a note."""
        if not yes('Player.HasVideo'):
            return
        kind, sig = p.get('src.hdrtype') or 'sdr', p.get('out.signal', '')
        notes = []  # (state, code, arg, todo)
        if not sig:
            head = ''
            notes.append(('note', 'unknown_output', '', ''))
        elif sig == 'dv':
            head = 'dv' if kind == 'dolbyvision' else 'vs10_dv'
        elif kind == 'dolbyvision':
            head = 'dv_sdr' if sig == 'sdr' else 'dv_hdr10'
            notes.append(('note', 'dv_not_native', '', ''))
        elif sig == 'sdr':
            head = 'sdr' if kind == 'sdr' else 'vs10_sdr'
        elif sig == 'hdr10plus':
            head = 'hdr10plus'
        elif sig == 'hlg':
            head = 'hlg'
        elif kind == 'hdr10plus':
            head = 'hdr10plus_hdr10'
            if self.tv and 'HDR10+' not in self.tv['hdr']:
                notes.append(('note', 'hdr10plus_not_sent', 'display', ''))
        else:
            head = 'hdr10' if kind == 'hdr10' else 'vs10_hdr10'
        if head.startswith('vs10'):
            notes.append(('note', 'converted', '', ''))
        if self.lost >= 3:
            notes.insert(0, ('warn', 'frames_dropped', self.lost, 'system'))
        fps = number(info('Player.Process(videofps)'))
        if not rate_fits(self.rate, fps):
            notes.append(('warn', 'rate_mismatch', '', 'rate' if self.slow.get('_adjust') == 0 else 'ratemode'))
        why = p.get('audio.why')
        if why:
            notes.append(('note', 'audio_decoded', why,
                          {'syncdisplay': 'sync', 'passthroughoff': 'passthrough', 'codecoff': 'codec'}[why]))
        notes.sort(key=lambda n: n[0] != 'warn')
        first = notes[0] if notes else ('ok', 'ok', '', '')
        p['sum.head'] = head
        p['sum.state'], p['sum.code'], p['sum.arg'], p['sum.todo'] = first
        p['sum.more'] = max(0, len(notes) - 1)

    takes = None  # Mb/s
    frames = ()
    rate, lost, stopped = None, 0, False
