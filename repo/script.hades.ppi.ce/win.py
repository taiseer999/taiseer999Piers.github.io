import glob
import threading

import xbmc
import xbmcaddon
import xbmcgui
import ceinfo
import hvars
import look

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


def _home():
    return xbmcgui.Window(10000)


class Win(xbmcgui.WindowXMLDialog):
    def onInit(self):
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
    if b is not None and a != b:
        home.setProperty('hppi.aspdiff', '1')
    else:
        home.clearProperty('hppi.aspdiff')


def _heights():
    # 0 (off), 2 or 4 height channels; the old on/off setting ('true') meant four
    v = xbmcaddon.Addon(look.ID).getSetting('atmos_heights')
    return {'2': 2, '4': 4, 'true': 4}.get(v, 0)


def _speakers(home):
    # hppi.spk is hades.audio.spk; for Atmos / DTS:X (objects, passthrough) the height channels are added, if the setting says so:
    # two (7.1.2 / 5.1.2: the front pair) or four (7.1.4 / 5.1.4)
    spk = home.getProperty('hades.audio.spk')
    codec = ceinfo.info('VideoPlayer.AudioCodec')
    n = _heights()
    if spk and n and (codec in ('truehd_atmos', 'eac3_ddp_atmos') or codec.startswith('dtshd_ma_x')):
        for ch in ('TFL', 'TFR', 'TBL', 'TBR')[:n]:
            if ';%s;' % ch not in spk:
                spk = spk.rstrip(';') + ';%s;' % ch
    if spk:
        home.setProperty('hppi.spk', spk)
    else:
        home.clearProperty('hppi.spk')


def _watch(w):
    # the window goes when the video ends
    mon = xbmc.Monitor()
    n = 0
    while not mon.waitForAbort(0.03):
        if CURRENT is not w:
            return
        n += 1
        if xbmc.getCondVisibility('Window.IsActive(seekbar)'):
            # the core opens it on left/right: it only goes away, nothing is seeked
            xbmc.executebuiltin('Dialog.Close(seekbar,true)')
        if n % 16 == 0 and VARS is not None:
            VARS.publish(_home())  # the variables of the window, twice a second
            _aspect(_home())
            _speakers(_home())
        if _home().getProperty(CLOSE):
            close_current()
            return
        if not xbmc.getCondVisibility('Player.HasVideo'):
            close_current()
            return


def _cpu_mhz():
    # the average clock of the cores, from cpufreq
    v = []
    for f in glob.glob('/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq'):
        t = ceinfo.read(f)
        if t.isdigit():
            v.append(int(t) // 1000)
    return str(round(sum(v) / len(v))) if v else ''


def _gpu_mhz():
    # Mali: mpgpu of Amlogic, or devfreq; the unit (Hz, kHz or MHz) differs between the drivers
    for f in ['/sys/class/mpgpu/cur_freq'] + glob.glob('/sys/class/devfreq/*mali*/cur_freq'):
        t = ceinfo.read(f)
        if t.isdigit() and int(t):
            v = int(t)
            return str(v // 1000000 if v >= 10000000 else v // 1000 if v >= 10000 else v)
    return ''


def _ram_used(home):
    # "1918 / 7574" -> "1918"
    t = home.getProperty('hades.sys.memory')
    return t.split('/')[0].strip() if t else ''


EXTRA = ('hppi.cpumhz', 'hppi.gpumhz', 'hppi.ramused')


def _values_loop(w):
    mon = xbmc.Monitor()
    home = _home()
    n = 0
    while CURRENT is w:
        VALUES.tick()
        if n % 4 == 0:
            for name, val in zip(EXTRA, (_cpu_mhz(), _gpu_mhz(), _ram_used(home))):
                if val:
                    home.setProperty(name, val)
                else:
                    home.clearProperty(name)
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
    w = None
    try:
        look.generate(path)
        VARS = hvars.Vars(look.includes_file(path))
        VALUES = ceinfo.Provider(_home())
        VALUES.lang = look.language()
        VALUES.tick()  # the values first; the variables are worked out from them
        VARS.publish(_home())
        _aspect(_home())
        _speakers(_home())
        w = Win('PlayerInfo.xml', path, 'Default', '1080i')
        CURRENT = w
        _home().setProperty(SHOW, 'true')
        threading.Thread(target=_watch, args=(w,), daemon=True).start()
        threading.Thread(target=_values_loop, args=(w,), daemon=True).start()
        w.doModal()
    finally:
        CURRENT = None
        if VALUES is not None:
            VALUES.stop()
        if VARS is not None:
            VARS.clear(_home())
        for name in (PROP, SHOW, STARTING, CLOSE, 'hppi.aspdiff', 'hppi.spk') + EXTRA:
            _home().clearProperty(name)
        del w
