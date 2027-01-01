"""The fonts of the window (Hades Sans) in the skin in use.

Kodi looks up the font names of an add-on window in the skin, not in the add-on. Without these the window works too, with the
fonts of the skin. Only a skin of the user's own can be written: the system skins are read-only.
The service puts them there by itself (service.py), and again after an update of the skin.
"""
import os
import re
import shutil
import xml.etree.ElementTree as ET

import xbmc
import xbmcaddon
import xbmcgui

import look

FONT_END = '<!-- /hppi-fonts -->'
FONT_FILES = ('HadesSans-Regular.ttf', 'HadesSans-Medium.ttf')
OLD_FILES = ('Inter-Regular.ttf', 'Inter-Bold.ttf')  # of the versions before 1.6


def install(addon_path):
    L, skin = xbmcaddon.Addon().getLocalizedString, xbmc.getSkinDir()
    if install_fonts(addon_path):
        _done(L(32092) % skin)
    else:
        xbmcgui.Dialog().ok('Hades PPI', L(32093) % skin)


def remove(addon_path):
    xbmcaddon.Addon().setSetting('keep_fonts', 'false')  # or the service would put them back
    remove_fonts()
    _done(xbmcaddon.Addon().getLocalizedString(32094) % xbmc.getSkinDir())


def _strip_fonts(text):
    return re.sub(r'[ \t]*%s.*?%s\n?' % (r'<!-- hppi-fonts[^>]*-->', re.escape(FONT_END)), '', text, flags=re.S)


def _write(path, text):
    """Whole or not at all: a broken Font.xml would leave the skin without text."""
    tmp = path + '.hppi-new'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)


def install_fonts(addon_path):
    """The fonts with names of their own (hppi_font10...) into every fontset of the skin; True when done."""
    fx, fd = look.skin_font_files()
    if not fx or not os.path.exists(fx) or not os.access(os.path.dirname(fx), os.W_OK):
        return False
    try:
        src = ET.parse(os.path.join(addon_path, 'resources', 'skins', 'Default', '1080i', 'Font.xml')).getroot()
        block = look.FONT_MARK + '\n'
        for f in src.iter('font'):
            block += '\t\t<font><name>hppi_%s</name><filename>hppi-%s</filename><size>%s</size>%s</font>\n' % (
                f.findtext('name'), f.findtext('filename'), f.findtext('size'),
                '<linespacing>%s</linespacing>' % f.findtext('linespacing') if f.findtext('linespacing') else '')
        block += '\t\t' + FONT_END + '\n\t'
        with open(fx, encoding='utf-8') as f:
            text = _strip_fonts(f.read())
        if '</fontset>' not in text:
            return False
        os.makedirs(fd, exist_ok=True)
        for n in FONT_FILES:
            shutil.copyfile(os.path.join(addon_path, 'resources', 'skins', 'Default', 'fonts', n), os.path.join(fd, 'hppi-' + n))
        _write(fx, text.replace('</fontset>', block + '</fontset>'))
        _drop(fd, OLD_FILES)
        return True
    except Exception as e:
        xbmc.log('script.hades.ppi.ce: fonts into the skin: %r' % (e,), xbmc.LOGWARNING)
        return False


def _drop(folder, names):
    for n in names:
        p = os.path.join(folder, 'hppi-' + n)
        if os.path.exists(p):
            os.remove(p)


def keep_fonts(addon_path):
    """For the service: the fonts into the skin in use where they are not. True when the skin has to be read again."""
    fx, _ = look.skin_font_files()
    if not fx or look.fonts_installed() or not os.access(fx, os.W_OK):
        return False
    return install_fonts(addon_path)


def reload_skin():
    """Kodi reads the skin again, with the fonts in it."""
    xbmcgui.Window(10000).setProperty(look.LOADED, xbmc.getSkinDir() + look.FONT_MARK)
    xbmc.executebuiltin('ReloadSkin()')


def ready(addon_path):
    """Before the window opens: its fonts, if the service found no quiet moment for them. Once; the video stops for a moment."""
    if xbmcaddon.Addon(look.ID).getSetting('keep_fonts') == 'false' or look.fonts_loaded():
        return
    if not look.fonts_installed():
        keep_fonts(addon_path)
    if not look.fonts_installed():  # a skin that cannot be written: the fonts that it has
        return
    xbmc.log('script.hades.ppi.ce: the skin is read again for the fonts of the window', xbmc.LOGINFO)
    mon = xbmc.Monitor()
    reload_skin()
    mon.waitForAbort(0.7)
    for _ in range(60):  # until the video is back
        if xbmc.getCondVisibility('Window.IsActive(fullscreenvideo) | !Player.HasVideo') or mon.waitForAbort(0.1):
            break
    mon.waitForAbort(0.3)


def remove_fonts():
    fx, fd = look.skin_font_files()
    if not fx:
        return
    try:
        with open(fx, encoding='utf-8') as f:
            text = f.read()
        if FONT_END in text:
            _write(fx, _strip_fonts(text))
        _drop(fd, FONT_FILES + OLD_FILES)
    except Exception as e:
        xbmc.log('script.hades.ppi.ce: fonts out of the skin: %r' % (e,), xbmc.LOGWARNING)


def _done(text):
    xbmcgui.Dialog().notification('Hades PPI', text, xbmcgui.NOTIFICATION_INFO, 4000)
    xbmcgui.Window(10000).clearProperty(look.LOADED)
    if not xbmc.getCondVisibility('Player.HasVideo'):
        if look.fonts_installed():
            reload_skin()
        else:
            xbmc.executebuiltin('ReloadSkin()')
