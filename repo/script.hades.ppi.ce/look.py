"""The colours and the shape of the window: the settings of the add-on go into PlayerInfo.xml.

resources/template/PlayerInfo.tpl.xml has @@token:AARRGGBB@@ where a colour goes, with the one of LibreELEC Hades 3.1; that
one is used unless the setting "Look" says "My colours". This makes
resources/skins/Default/1080i/PlayerInfo.xml from it each time the window opens (only when it changed).
"""
import os
import re
import time

import xbmc
import xbmcaddon
import xbmcgui

ID = 'script.hades.ppi.ce'
MEDIA = 'special://home/addons/%s/resources/media/' % ID

HADES_PANEL = ('<control type="image"><left>0</left><top>0</top><width>1824</width><height>796</height>'
               '<texture border="37" colordiffuse="F2111217">' + MEDIA + 'shapes/r37.png</texture><aspectratio>stretch</aspectratio></control>')
OWN_PANEL = ('<control type="image"><left>-1</left><top>-1</top><width>1826</width><height>798</height>'
             '<texture@@rb@@ colordiffuse="@@bg_border@@">@@rtex@@</texture><aspectratio>stretch</aspectratio></control>\n'
             '<control type="image"><left>0</left><top>0</top><width>1824</width><height>796</height>'
             '<texture@@pb@@ colordiffuse="@@bg_main@@">@@ptex@@</texture><aspectratio>stretch</aspectratio></control>')

TEXT = {
    't_main': 'EEF1F6', 't_label': '8C93A1', 't_value': 'B6BDC9', 't_section': 'A9B6CC',
    't_accent': 'FFDEB3', 't_warn': 'F2A23C', 't_ok': '7FD18B', 't_spk_on': '0D0E12', 't_spk_off': '6C7482', 't_hgt_on': '0D0E12',
}
# token -> (setting prefix, default RRGGBB)
BACKGROUNDS = {
    'bg_main': ('bg_main', '0D0E12'), 'bg_card': ('bg_card', '1E2128'), 'bg_card2': ('bg_card2', '2A2E37'),
    'bg_box': ('bg_box', '14171C'), 'bg_btn': ('bg_btn', '15181E'), 'bg_sel': ('bg_sel', 'FFDEB3'),
    'bg_tab': ('bg_tab', '20242C'), 'bg_spk_on': ('bg_spk_on', 'FFDEB3'), 'bg_hgt_on': ('bg_hgt_on', '4FC3F7'), 'bg_spk_off': ('bg_spk_off', '0D0E12'),
}
BORDER = ('bg_border', '262A33')


def _hex(value):
    v = (value or '').strip().lstrip('#').upper()
    return v if re.fullmatch(r'[0-9A-F]{6}|[0-9A-F]{8}', v) else ''


def _argb(v, alpha=0xFF):
    return v if len(v) == 8 else '%02X%s' % (alpha, v)


def colour_map(addon):
    def pick(setting, default, custom_id=None):
        return _hex(addon.getSetting(custom_id or setting + '_custom')) or _hex(addon.getSetting(setting)) or default

    m = {tok: _argb(pick(tok, default)) for tok, default in TEXT.items()}
    for tok, (prefix, default) in BACKGROUNDS.items():
        v = pick(prefix + '_color', default, prefix + '_custom')
        try:
            p = int(addon.getSetting(prefix + '_alpha'))
        except ValueError:
            p = 100
        m[tok] = _argb(v, max(1, round(max(0, min(100, p)) * 255 / 100)))
    if addon.getSetting('round_panel') != 'false':
        m.update(sb=' border="12"', stex=MEDIA + 'round-small.png', pb=' border="24"', ptex=MEDIA + 'panel-round.png',
                 hl_l='26', hl_w='1708', rtex=MEDIA + 'panel-ring.png', rb=' border="24"')
    else:
        m.update(sb='', stex='colors-white.png', pb='', ptex='colors-white.png', hl_l='0', hl_w='1760',
                 rtex='colors-white.png', rb='')
        if not m['bg_main'].upper().startswith('FF'):
            m.update(rtex=MEDIA + 'panel-ring-sq.png', rb=' border="1"')
    if addon.getSetting('show_lines') == 'true':
        m.update(ln_top='66DBE6FF', ln_a='FFDBE6FF')
    else:
        m.update(ln_top='01000000', ln_a='01000000')
    m['bg_border'] = _argb(pick(BORDER[0] + '_color', BORDER[1], BORDER[0] + '_custom'))
    # the panel (1824 x 796) sits 124 px from the top, as in the player information of Hades; docked, like the panel of the CB1
    # (its glass ends about 8 px above the bottom)
    if addon.getSetting('dock_bottom') == 'true':
        m.update(ptop='276')
    else:
        m.update(ptop='124')
    return m


def language(addon=None):
    """'hu' or 'en': the setting, or (automatic) the language of Kodi; anything but Hungarian is English."""
    addon = addon or xbmcaddon.Addon(ID)
    v = addon.getSetting('lang')
    if v in ('hu', 'en'):
        return v
    try:
        return 'hu' if xbmc.getLanguage(xbmc.ISO_639_1).lower().startswith('hu') else 'en'
    except Exception:  # the language of Kodi is not known
        return 'en'


def includes_file(path):
    return os.path.join(path, 'resources', 'skins', 'Default', '1080i',
                        'Includes.en.xml' if language() == 'en' else 'Includes.xml')


# the fonts of the window, and what the skin gives in their place where they could not be put into it
FONTS = {'HadesPanel': 'font10', 'HadesPanelValue': 'font10', 'HadesPanelHead': 'font12', 'HadesPanelSmall': 'font10', 'HadesHeading': 'font32',
         'HadesScopeSecond': 'font32', 'HadesScopeTab': 'font10', 'HadesScopeUnit': 'font10', 'HadesScopeLabel': 'font10', 'HadesScopeTick': 'font10'}
FONT_MARK = '<!-- hppi-fonts 3.1 -->'


def skin_font_files():
    """(Font.xml, the fonts folder) of the skin in use, or (None, None)."""
    import xml.etree.ElementTree as ET
    try:
        root = xbmcaddon.Addon(xbmc.getSkinDir()).getAddonInfo('path')
        res = list(ET.parse(os.path.join(root, 'addon.xml')).getroot().iter('res'))
        pick = [r for r in res if r.get('default') == 'true'] or [r for r in res if r.get('aspect') == '16:9'] or res
        return os.path.join(root, pick[0].get('folder'), 'Font.xml'), os.path.join(root, 'fonts')
    except Exception:
        return None, None


def fonts_installed():
    """The fonts of the add-on are in the skin in use (put there by the install button)."""
    fx, fd = skin_font_files()
    try:
        with open(fx, encoding='utf-8') as f:
            return FONT_MARK in f.read() and os.path.exists(os.path.join(fd, 'hppi-HadesSans-Regular.ttf'))
    except Exception:
        return False


LOADED = 'hppi.fonts'  # of the Home window: the skin whose fonts Kodi has read since they are in it


def _started():
    """When Kodi was started (seconds), or None where that cannot be read."""
    try:
        with open('/proc/self/stat') as f:
            ticks = int(f.read().rsplit(')', 1)[1].split()[19])
        with open('/proc/uptime') as f:
            up = float(f.read().split()[0])
        return time.time() - up + ticks / os.sysconf('SC_CLK_TCK')
    except Exception:
        return None


def fonts_loaded():
    """They are in the skin, and Kodi has read the skin since: a font that it does not know is drawn with another one."""
    if not fonts_installed():
        return False
    home = xbmcgui.Window(10000)
    mark = xbmc.getSkinDir() + FONT_MARK
    if home.getProperty(LOADED) == mark:
        return True
    start = _started()
    if start is not None and os.stat(skin_font_files()[0]).st_mtime > start - 1:
        return False
    home.setProperty(LOADED, mark)
    return True


def value_row():
    """How much lower a value has to be for its text to stay beside the name of its row, where the fonts of the skin are
    made smaller or larger (AB Tools does that)."""
    try:
        with open(skin_font_files()[0], encoding='utf-8') as f:
            m = re.search(r'<name>hppi_HadesPanelValue</name>.*?<size>(\d+)</size>', f.read(), re.S)
        less = 25 - int(m.group(1)) if fonts_loaded() else 0
    except (OSError, AttributeError, ValueError, TypeError):
        less = 0
    return '%g' % (-0.5 + (round(0.72 * less + 0.8) if less > 0 else round(0.72 * less) if less else 0))


def font_map():
    on = fonts_loaded()
    return {'fn_' + n: ('hppi_' + n if on else other) for n, other in FONTS.items()}


def generate(path):
    """Write PlayerInfo.xml from the template and the settings; returns True when it was written."""
    addon = xbmcaddon.Addon(ID)
    m = colour_map(addon)
    m.update(font_map())
    with open(os.path.join(path, 'resources', 'template', 'PlayerInfo.tpl.en.xml' if language(addon) == 'en' else 'PlayerInfo.tpl.xml'), encoding='utf-8') as f:
        text = f.read()
    own = addon.getSetting('theme') == 'own'
    m['frame'] = 'false' if addon.getSetting('show_title') == 'false' or addon.getSetting('dock_bottom') == 'true' else 'true'
    m['panel'] = OWN_PANEL if own else HADES_PANEL
    text = text.replace('@@panel@@', m['panel']).replace('@@vtop@@', value_row())
    text = re.sub(r'@@(\w+):([0-9A-F]{8})@@', lambda g: m.get(g.group(1)) or g.group(2) if own else g.group(2), text)
    text = re.sub(r'@@(\w+)@@', lambda g: m.get(g.group(1), ''), text)
    out = os.path.join(path, 'resources', 'skins', 'Default', '1080i', 'PlayerInfo.xml')
    try:
        with open(out, encoding='utf-8') as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    with open(out, 'w', encoding='utf-8') as f:
        f.write(text)
    return True


RESET_KEEP = ('reset_look', 'lang')


def reset_look(path):
    """Colours, opacities, shape and lines back to the defaults."""
    with open(os.path.join(path, 'resources', 'settings.xml'), encoding='utf-8') as f:
        xml = f.read()
    addon = xbmcaddon.Addon(ID)
    n = 0
    for sid, default in re.findall(r'<setting id="(\w+)" type="(?:string|integer|boolean)" label="\d+"[^>]*>'
                                   r'<level>0</level><default>([^<]*)</default>', xml):
        if sid in RESET_KEEP or sid.startswith('web_') or sid == 'mdblist_key':
            continue
        addon.setSetting(sid, default)
        n += 1
    return n
