import math
import os
import re
import time

import xbmc
import xbmcaddon
import xbmcgui

import ceinfo
import lib
import look
import output
import skinfile
import web

WEB = web.Web()

# Per-core CPU load for skins, the same Window(Home) properties as service.cb1.ppi:
#   cb1.cores  = '| 18 | 24 | 02 |'   cb1.coresc = '18|24|02' (compact)   cb1.cpu = '14%' (average)
CPU_VALUE_COLOUR = 'FFFFFFFF'   # busy cores
CPU_ZERO_COLOUR = 'FF808080'    # idle cores (00)
CPU_SEP_COLOUR = '80FFFFFF'     # separator of the compact line (white, 50 % opaque)
CPU_PROPS = ('cb1.cores', 'cb1.coresc', 'cb1.cpu')
_CORE = re.compile(r'#(\d+):\s*([^%\s]+)%')
_last = {}


def core_loads(raw):
    """Per-core load from System.CpuUsage; a nan core keeps its last value."""
    out = []
    for core, val in _CORE.findall(raw or ''):
        try:
            v = float(val)
        except ValueError:
            continue
        i = int(core)
        if math.isfinite(v):
            v = max(0.0, min(v, 100.0))
            _last[i] = v
        elif i in _last:
            v = _last[i]
        else:
            continue
        out.append(v)
    return out


def clear_cpu(home):
    for k in CPU_PROPS:
        home.clearProperty(k)


def publish_cpu(home):
    loads = core_loads(xbmc.getInfoLabel('System.CpuUsage'))
    if not loads:
        clear_cpu(home)
        return
    two = []
    for v in loads:
        t = '%02d' % min(int(v), 99)
        col = CPU_ZERO_COLOUR if t == '00' else CPU_VALUE_COLOUR
        two.append('[COLOR %s]%s[/COLOR]' % (col, t))
    home.setProperty('cb1.cores', '| ' + ' | '.join(two) + ' |')
    home.setProperty('cb1.coresc', ('[COLOR %s]|[/COLOR]' % CPU_SEP_COLOUR).join(two))
    home.setProperty('cb1.cpu', '%d%%' % round(sum(loads) / len(loads)))


class Mon(xbmc.Monitor):
    pending = 0.0

    def onNotification(self, sender, method, data):
        if method.startswith('VideoLibrary.On'):
            import media
            media.bump()

    def onSettingsChanged(self):
        self.pending = time.time()


# when the skin can be read again without anybody noticing: the first page, nothing plays and nothing is open
QUIET = 'Window.IsActive(home) + !Player.HasMedia + !System.HasModalDialog + !System.HasActiveModalDialog'


def skin_mark():
    """Changes with every update of the skin in use."""
    fx, _ = look.skin_font_files()
    try:
        return os.stat(fx).st_mtime_ns if fx else 0
    except OSError:
        return 0


def main():
    mon = Mon()
    lib.ADDON = xbmcaddon.Addon(lib.ID)
    WEB.apply()
    # the height channels were an on/off setting before: on meant four
    old = lib.ADDON.getSetting('atmos_heights')
    if old in ('true', 'false'):
        lib.ADDON.setSetting('atmos_heights', '4' if old == 'true' else 'off')
    home = xbmcgui.Window(10000)
    values = None
    film = ceinfo.Recorder(home)
    line = output.Line()
    skin = None  # the one whose fonts were looked at
    fresh = False  # they were put into it, and Kodi has not read them
    while not mon.waitForAbort(1.0):
        try:
            now = (xbmc.getSkinDir(), skin_mark())
            if now != skin:
                skin = now
                if lib.ADDON.getSetting('keep_fonts') != 'false' and skinfile.keep_fonts(lib.ADDON.getAddonInfo('path')):
                    lib.log('the fonts of the window are in the skin %s now' % now[0])
                    home.clearProperty(look.LOADED)
                    skin = (now[0], skin_mark())
                    fresh = True
            # (read at a quiet moment; if none comes before the window is opened, it is done then: skinfile.ready)
            if fresh and xbmc.getCondVisibility(QUIET):
                fresh = False
                if look.fonts_installed() and not look.fonts_loaded():
                    skinfile.reload_skin()
        except Exception as e:
            lib.log('fonts: %r' % (e,), xbmc.LOGWARNING)
        try:
            if lib.ADDON.getSetting('cpu_props') != 'false':
                publish_cpu(home)
            else:
                clear_cpu(home)
        except Exception as e:
            lib.log('cpu property error: %s' % e, xbmc.LOGWARNING)
        try:
            if lib.ADDON.getSetting('follow_film') != 'false':
                film.tick()
                if lib.ADDON.getSetting('info_line') == 'true':
                    line.show(film.brief)
                else:
                    line.clear()
            else:
                film.clear()
                line.clear()
        except Exception as e:
            lib.log('film: %r' % (e,), xbmc.LOGWARNING)
        # the mobile app needs the values too; the window works them out itself while it is open
        want = (lib.ADDON.getSetting('web_enabled') == 'true' and xbmc.getCondVisibility('Player.HasVideo')
                and not home.getProperty('hades_ppi_window.open'))
        if want:
            if values is None:
                values = ceinfo.Provider(home)
            values.tick()
        elif values is not None:
            if not home.getProperty('hades_ppi_window.open'):
                values.clear()
            values = None
        if mon.pending and time.time() - mon.pending > 1.2:
            mon.pending = 0.0
            try:
                lib.ADDON = xbmcaddon.Addon(lib.ID)  # fresh settings
                WEB.apply()
            except Exception as e:
                lib.log('web apply error: %s' % e, xbmc.LOGWARNING)
    WEB.stop()
    clear_cpu(home)
    film.clear()
    line.clear()
    if values is not None:
        values.clear()


main()
