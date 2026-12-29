"""Plex-like audio / subtitle picker for the playback controls: one short list, the current track ticked, OK
switches. Kodi's own osdaudiosettings / osdsubtitlesettings stay behind the settings button."""
import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import strings as S
from resources.lib.actions import jsonrpc, log

HOME = xbmcgui.Window(10000)
RIGHT, BOTTOM = 1824, 930     # right edge of the controls' track buttons, top of the button row
ROW, MAX_ROWS = 60, 8

CODECS = {'dtshd_ma': 'DTS-HD MA', 'dtshd_hra': 'DTS-HD HRA', 'dts': 'DTS', 'truehd': 'TrueHD', 'eac3': 'Dolby Digital+',
          'ac3': 'Dolby Digital', 'aac': 'AAC', 'flac': 'FLAC', 'opus': 'Opus', 'mp3': 'MP3', 'pcm_s16le': 'PCM',
          'pcm_s24le': 'PCM', 'hdmv_pgs_subtitle': 'PGS', 'pgs': 'PGS', 'subrip': 'SRT', 'srt': 'SRT', 'ass': 'ASS',
          'ssa': 'SSA', 'dvd_subtitle': 'VobSub', 'dvdsub': 'VobSub', 'webvtt': 'WebVTT', 'mov_text': 'Text'}
CHANNELS = {1: 'Mono', 2: '2.0', 3: '2.1', 6: '5.1', 7: '6.1', 8: '7.1'}


def language(code, name):
    lang = xbmc.convertLanguage(code, xbmc.ENGLISH_NAME) if code else ''
    if xbmc.getLanguage(xbmc.ISO_639_1) == 'de' and code:
        lang = {'de': 'Deutsch', 'ger': 'Deutsch', 'deu': 'Deutsch', 'en': 'Englisch', 'eng': 'Englisch',
                'ja': 'Japanisch', 'jpn': 'Japanisch', 'fr': 'Französisch', 'fre': 'Französisch', 'fra': 'Französisch',
                'es': 'Spanisch', 'spa': 'Spanisch', 'it': 'Italienisch', 'ita': 'Italienisch',
                'ko': 'Koreanisch', 'kor': 'Koreanisch', 'zh': 'Chinesisch', 'chi': 'Chinesisch'}.get(code, lang)
    if xbmc.getLanguage(xbmc.ISO_639_1) == 'ar' and code:
        lang = {'ar': 'العربية', 'ara': 'العربية', 'en': 'الإنجليزية', 'eng': 'الإنجليزية', 'fr': 'الفرنسية', 'fre': 'الفرنسية',
                'fra': 'الفرنسية', 'de': 'الألمانية', 'ger': 'الألمانية', 'deu': 'الألمانية', 'es': 'الإسبانية', 'spa': 'الإسبانية',
                'it': 'الإيطالية', 'ita': 'الإيطالية', 'ja': 'اليابانية', 'jpn': 'اليابانية', 'ko': 'الكورية', 'kor': 'الكورية',
                'zh': 'الصينية', 'chi': 'الصينية', 'zho': 'الصينية', 'tr': 'التركية', 'tur': 'التركية', 'ru': 'الروسية',
                'rus': 'الروسية', 'hi': 'الهندية', 'hin': 'الهندية', 'pt': 'البرتغالية', 'por': 'البرتغالية',
                'fa': 'الفارسية', 'per': 'الفارسية', 'fas': 'الفارسية', 'ur': 'الأردية', 'urd': 'الأردية'}.get(code, lang)
    return lang or name or '?'


def _entries(kind):
    props = jsonrpc('Player.GetProperties', playerid=1, properties=[
        'audiostreams', 'currentaudiostream', 'subtitles', 'currentsubtitle', 'subtitleenabled'])
    entries = []                 # (label, label2, value, active)
    if kind == 'audio':
        current = (props.get('currentaudiostream') or {}).get('index')
        for s in props.get('audiostreams') or []:
            detail = ' '.join(x for x in (CODECS.get(s.get('codec'), (s.get('codec') or '').upper()),
                                          CHANNELS.get(s.get('channels'), '')) if x)
            entries.append((language(s.get('language'), s.get('name')), detail, s['index'], s['index'] == current))
    else:
        enabled = props.get('subtitleenabled')
        current = (props.get('currentsubtitle') or {}).get('index') if enabled else None
        entries.append((S.get(S.OFF), '', 'off', not enabled))
        for s in props.get('subtitles') or []:
            detail = ' · '.join(x for x in (S.get(S.FORCED) if s.get('isforced') else '',
                                            CODECS.get(s.get('codec'), (s.get('codec') or '').upper())) if x)
            entries.append((language(s.get('language'), s.get('name')), detail, s['index'], s['index'] == current))
    if entries:   # Kodi's full dialog (offset, download, passthrough ...) stays one step away
        entries.append((S.get(S.MORE_OPTIONS), '', 'more', False))
    return entries


def _apply(kind, value):
    if value == 'more':
        xbmc.executebuiltin('ActivateWindow(osdaudiosettings)' if kind == 'audio' else 'ActivateWindow(osdsubtitlesettings)')
        return
    if kind == 'audio':
        jsonrpc('Player.SetAudioStream', playerid=1, stream=value)
    elif value == 'off':
        jsonrpc('Player.SetSubtitle', playerid=1, subtitle='off')
    else:
        jsonrpc('Player.SetSubtitle', playerid=1, subtitle=value, enable=True)
    log(f'{kind} track -> {value}')


class Picker(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.kind = kwargs['kind']
        self.entries = kwargs['entries']

    def onInit(self):
        self.setProperty('heading', S.get(S.AUDIO if self.kind == 'audio' else S.SUBTITLES))
        rows = min(len(self.entries), MAX_ROWS)
        height = 66 + rows * ROW + 14
        self.getControl(100).setPosition(RIGHT - 544, BOTTOM - height)
        self.getControl(101).setHeight(height)
        lst = self.getControl(50)
        lst.setHeight(rows * ROW)
        items = []
        for label, label2, _, active in self.entries:
            li = xbmcgui.ListItem(label, label2, offscreen=True)
            li.setProperty('active', '1' if active else '')
            items.append(li)
        lst.addItems(items)
        lst.selectItem(next((i for i, e in enumerate(self.entries) if e[3]), 0))
        self.setFocusId(50)

    def onClick(self, control_id):
        if control_id == 50:
            pos = self.getControl(50).getSelectedPosition()
            if 0 <= pos < len(self.entries):
                _apply(self.kind, self.entries[pos][2])
            self.close()


def pick(kind):
    """kind: 'audio' | 'subtitle' (OSD buttons -> NotifyAll(plexux,tracks_audio/tracks_subtitle))."""
    entries = _entries(kind)
    if len(entries) < 2:
        return
    HOME.setProperty('plexux_tracks_open', '1')      # the controls stay open meanwhile (player.osd_tick)
    try:
        win = Picker('script-plexux-tracks.xml', xbmcaddon.Addon().getAddonInfo('path'), 'default', '1080i',
                     kind=kind, entries=entries)
        win.doModal()
        del win
    finally:
        HOME.clearProperty('plexux_tracks_open')
