"""A title with several files: which one plays. PlexKodiConnect showed a list of file names; PlexUX asks on a page of its
own, before the start, and tells PlexKodiConnect the answer (addonpatch 'pkc-plexux-version')."""
import json
import os

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import menu, plex, warm
from resources.lib import strings as S
from resources.lib.actions import log
from resources.lib.tracks import CHANNELS, language

HOME = xbmcgui.Window(10000)
CHOSEN = 'plexux_version'            # "<rating key>:<number of the file>", read by PlexKodiConnect
VIDEO, AUDIO, SUBTITLE = 1, 2, 3     # Plex's stream types
CODECS = {'dca': 'DTS', 'truehd': 'TrueHD', 'eac3': 'Dolby Digital+', 'ac3': 'Dolby Digital', 'aac': 'AAC', 'flac': 'FLAC',
          'opus': 'Opus', 'mp3': 'MP3', 'pcm': 'PCM', 'h264': 'H.264', 'hevc': 'HEVC', 'av1': 'AV1', 'vc1': 'VC-1',
          'mpeg2video': 'MPEG-2', 'mpeg4': 'MPEG-4'}
SEP = '  ·  '
KEPT = 300                           # titles whose last file is remembered


def _streams(media, kind):
    return [s for part in media.get('Part') or [] for s in part.get('Stream') or [] if s.get('streamType') == kind]


def _number(value):
    text = f'{value:.1f}' if value < 100 else f'{value:.0f}'
    return text.replace('.', ',') if xbmc.getLanguage(xbmc.ISO_639_1) == 'de' else text


def _codec(stream):
    codec = stream.get('codec') or ''
    if codec == 'dca' and stream.get('profile') in ('ma', 'hra'):
        return 'DTS-HD ' + stream['profile'].upper()
    return CODECS.get(codec, codec.upper())


def picture(media):
    """'4K', 'Dolby Vision'"""
    resolution = str(media.get('videoResolution') or '')
    sharp = resolution.upper() if not resolution.isdigit() else resolution + 'p'
    video = (_streams(media, VIDEO) or [{}])[0]
    light = 'Dolby Vision' if video.get('DOVIPresent') else {
        'smpte2084': 'HDR10', 'arib-std-b67': 'HLG'}.get(video.get('colorTrc'), '')
    return sharp, light


def _short(names, most):
    names = list(dict.fromkeys(n for n in names if n))
    return SEP.join(names[:most]) + (f'  +{len(names) - most}' if len(names) > most else '')


def describe(media):
    """The texts of one file: what it looks like, how big it is, what it speaks."""
    part = (media.get('Part') or [{}])[0]
    size = sum(p.get('size') or 0 for p in media.get('Part') or [])
    minutes = round((media.get('duration') or 0) / 60000)

    def sound(s):
        atmos = 'Atmos' if 'atmos' in f"{s.get('title', '')} {s.get('extendedDisplayTitle', '')}".lower() else ''
        return ' '.join(x for x in (language(s.get('languageCode'), s.get('language')), _codec(s),
                                    CHANNELS.get(s.get('channels'), ''), atmos) if x)
    # a language that only has forced subtitles says so
    whole = {s.get('languageCode') for s in _streams(media, SUBTITLE) if not s.get('forced')}
    subtitles = [language(s.get('languageCode'), s.get('language')) + (
        '' if s.get('languageCode') in whole else f' ({S.get(S.FORCED)})') for s in _streams(media, SUBTITLE)]
    return {'picture': '  '.join(p for p in picture(media) if p),
            'size': f'{_number(size / 1e9)} GB' if size else '',
            'meta': SEP.join(x for x in (
                CODECS.get(media.get('videoCodec'), (media.get('videoCodec') or '').upper()),
                media.get('bitrate') and f"{_number(media['bitrate'] / 1000)} Mbit/s",
                minutes and (f'{minutes // 60} h {minutes % 60} m' if minutes >= 60 else f'{minutes} m'),
                (media.get('container') or '').upper()) if x),
            'audio': _short([sound(s) for s in _streams(media, AUDIO)], 4),
            'subtitles': _short(subtitles, 6) or S.get(S.NO_SUBTITLES),
            'file': os.path.splitext(os.path.basename(part.get('file') or ''))[0]}


# ---------------------------------------------------------------- which one
def _store():
    return os.path.join(plex.xbmcvfs_path('special://profile/addon_data/script.plexux.helper/'), 'versions.json')


def _load():
    try:
        with open(_store()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _remember(rating_key, media):
    """The file of this title, and what kind of file it was: the next episode takes the same kind without asking."""
    known = _load()
    titles = known.get('titles') or {}
    titles.pop(rating_key, None)
    titles[rating_key] = media.get('id')
    known = {'titles': dict(list(titles.items())[-KEPT:]), 'like': [*picture(media), media.get('bitrate') or 0]}
    try:
        with open(_store() + '.tmp', 'w') as f:
            json.dump(known, f)
        os.replace(_store() + '.tmp', _store())
    except OSError as exc:
        log(f'version not remembered: {exc!r}', xbmc.LOGWARNING)


def likely(rating_key, files):
    """Number of the file played last time, else of the one that is most like the last file chosen anywhere."""
    known = _load()
    last = (known.get('titles') or {}).get(rating_key)
    for n, media in enumerate(files):
        if last is not None and media.get('id') == last:
            return n
    like = known.get('like')
    if not like:
        return 0

    def distance(n):
        sharp, light = picture(files[n])
        return sharp != like[0], light != like[1], abs((files[n].get('bitrate') or 0) - like[2])
    return min(range(len(files)), key=distance)


def settle(rating_key, title='', subtitle='', art=None, ask=False):
    """Decide which file of a title plays. False: the user went back instead of choosing."""
    rating_key = str(rating_key or '')
    if not ask and rating_key and HOME.getProperty(CHOSEN).startswith(rating_key + ':'):
        return True                                       # just asked for
    HOME.clearProperty(CHOSEN)
    files = plex.metadata(rating_key).get('Media') or [] if rating_key else []
    if len(files) < 2 or plex.pkc_setting('firstVideoStream') == 'true':
        return True
    number = likely(rating_key, files)
    if ask:
        number = choose(title, subtitle, files, number, rating_key, art)
        if number < 0:
            return False
        _remember(rating_key, files[number])
    HOME.setProperty(CHOSEN, f'{rating_key}:{number}')
    log(f'version {number + 1} of {len(files)} for {rating_key}{"" if ask else " (like the last one)"}')
    return True


def chosen(rating_key):
    """Number of the file that was decided on for this start, else None."""
    key, _, number = HOME.getProperty(CHOSEN).partition(':')
    return int(number) if key and key == str(rating_key) else None


# ---------------------------------------------------------------- page
class Versions(menu.Menu):
    def fill(self, control):
        items = []
        for media in self.options:
            texts = describe(media)
            li = xbmcgui.ListItem(texts.pop('picture'), offscreen=True)
            li.setProperties(texts)
            items.append(li)
        control.addItems(items)
        control.selectItem(self.selected)


def choose(title, subtitle, files, selected, rating_key=None, art=None):
    """Returns the number of the chosen file or -1."""
    win = Versions('script-plexux-versions.xml', xbmcaddon.Addon('script.plexux.helper').getAddonInfo('path'), 'default',
                   '1080i', title=title, subtitle=SEP.join(t for t in (S.get(S.WHICH_VERSION), subtitle) if t), options=files,
                   selected=selected, rating_key=rating_key, colors=warm.colours(rating_key), art=art)
    win.doModal()
    choice = win.choice
    del win
    return choice
