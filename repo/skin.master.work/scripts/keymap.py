# -*- coding: utf-8 -*-
"""MasterWork: the Back button stops the video while you are watching.

Kodi skins cannot change what Back does in the full screen player, so this writes a small keymap
(special://profile/keymaps/masterwork-back-stop.xml) and asks Kodi to reload its keymaps. It only
changes the full screen video; menus, the OSD and the pause screen keep their normal Back.
(Until 1.31.27 this file also made the Enter key finish the on-screen keyboard. Many remotes - CoreELEC especially -
send their OK button as the Enter key, so OK on a letter closed the keyboard. That part is gone; the file is rewritten.)
Set Skin.String(masterwork.backstop) to "off" (or delete the file) to get the old behaviour back.
Runs from the Home screen; it does nothing when the file is already right.
3.0.4 (#37): these files live in Kodi's profile, so Kodi also reads them under another skin. There
special://skin/ is that other skin and the scripts are missing: OK, the menu key and Back did nothing. The keymaps now
point to MasterWork's own folder (each script does Kodi's normal action under another skin), and remove_all() takes them
away as soon as you switch to another skin (helper.py).
"""
import xbmc
import xbmcvfs

DIR = "special://profile/keymaps/"
SKIN = "skin.master.work"
SCRIPTS = "special://home/addons/skin.master.work/scripts/"     # not special://skin/: that is the other skin after a switch
PATH = DIR + "masterwork-back-stop.xml"
KEYMAP = """<keymap>
    <FullscreenVideo>
        <keyboard>
            <backspace>RunScript(special://home/addons/skin.master.work/scripts/fsback.py)</backspace>
            <escape>RunScript(special://home/addons/skin.master.work/scripts/fsback.py)</escape>
            <browser_back>RunScript(special://home/addons/skin.master.work/scripts/fsback.py)</browser_back>
        </keyboard>
        <remote>
            <back>RunScript(special://home/addons/skin.master.work/scripts/fsback.py)</back>
        </remote>
    </FullscreenVideo>
</keymap>
"""


def log(text):
    xbmc.log(f"[skin.master.work] keymap: {text}", xbmc.LOGINFO)


def current():
    if not xbmcvfs.exists(PATH):
        return None
    with xbmcvfs.File(PATH) as fh:
        return fh.read()


OK_PATH = DIR + "masterwork-ok-page.xml"
OK_KEYMAP = """<keymap>
    <videos>   <!-- Kodi's keymap name for MyVideoNav.xml (the video lists); "MyVideoNav" itself is not recognised -->
        <!-- holding OK still opens the context menu: once a key is mapped here, Kodi ignores the global long press -->
        <keyboard>
            <return>RunScript(special://home/addons/skin.master.work/scripts/openitem.py)</return>
            <return mod="longpress">RunScript(special://home/addons/skin.master.work/scripts/ctx.py)</return>
            <enter>RunScript(special://home/addons/skin.master.work/scripts/openitem.py)</enter>
            <enter mod="longpress">RunScript(special://home/addons/skin.master.work/scripts/ctx.py)</enter>
        </keyboard>
        <remote>
            <select>RunScript(special://home/addons/skin.master.work/scripts/openitem.py)</select>
            <select mod="longpress">RunScript(special://home/addons/skin.master.work/scripts/ctx.py)</select>
        </remote>
    </videos>
</keymap>
"""


# 2.1.51: the menu key / holding OK in the video lists goes through ctx.py: on the episodes row of the series page
# (view 56) Kodi would show the menu of the selected season; ctx.py shows the episode's own menu there, Kodi's elsewhere
CTX_PATH = DIR + "masterwork-ctx.xml"
CTX = "RunScript(" + SCRIPTS + "ctx.py)"
CTX_KEYMAP = """<keymap>
    <videos>
        <keyboard>
            <c>%(c)s</c>
            <menu>%(c)s</menu>
            <return mod="longpress">%(c)s</return>
            <enter mod="longpress">%(c)s</enter>
        </keyboard>
        <remote>
            <menu>%(c)s</menu>
            <title>%(c)s</title>
            <select mod="longpress">%(c)s</select>
        </remote>
    </videos>
</keymap>
""" % {"c": CTX}


HOME_PATH = DIR + "masterwork-home.xml"
BTN = "ActivateWindow(Home)"
def _home_keymap():
    body = (
        "        <keyboard>\n"
        "            <browser_home>%(b)s</browser_home>\n"
        "            <home>%(b)s</home>\n"
        "            <homepage>%(b)s</homepage>\n"
        "        </keyboard>\n"
        "        <remote>\n"
        "            <start>%(b)s</start>\n"
        "            <rootmenu>%(b)s</rootmenu>\n"
        "        </remote>\n"
    ) % {"b": BTN}
    out = "<keymap>\n"
    # the info page (movieinformation) and the players have their own sections in Kodi's keymaps, so they are named too
    # (not in <global>: there the Home key of a keyboard stays "first item of the list")
    for win in ("MovieInformation", "FullscreenVideo", "VideoOSD", "SeekBar", "VideoMenu"):
        out += "    <%s>\n%s    </%s>\n" % (win, body, win)
    out += "    <global>\n%s    </global>\n" % body.replace("            <home>%s</home>\n" % BTN, "")
    return out + "</keymap>\n"


HOME_KEYMAP = _home_keymap()

# Touch screens (phones, tablets): Kodi only passes a touch to a Home row that is completely on screen, so rows that peek
# in at the bottom cannot be touched. A quick swipe up / down moves to the next / previous row instead; that row then
# scrolls fully into view and can be touched. Switch off: Skin.String(masterwork.touchswipe) = off.
TOUCH_PATH = DIR + "masterwork-touch.xml"
TOUCH_KEYMAP = """<keymap>
    <Home>
        <touch>
            <swipe direction="up">Down</swipe>
            <swipe direction="down">Up</swipe>
        </touch>
    </Home>
</keymap>
"""


# 0.78.0: Arabic = the Home screen is mirrored (Includes_RTL.xml), so Left and Right are swapped there:
# the arrow keys go the way they point (the first item of a row is on the right, the next one to its left).
RTL_PATH = DIR + "masterwork-rtl.xml"
RTL_KEYMAP = """<keymap>
    <Home>
        <keyboard>
            <left>Right</left>
            <right>Left</right>
        </keyboard>
        <remote>
            <left>Right</left>
            <right>Left</right>
        </remote>
    </Home>
</keymap>
"""


def rtl_wanted():
    return bool(xbmc.getCondVisibility("String.StartsWith(System.Language,Arabic) + !Skin.HasSetting(masterwork.rtl.off)"))


def rtl():
    """Home onload, when the language (or the switch) changed: only the Left / Right keymap."""
    changed = sync(RTL_PATH, RTL_KEYMAP, xbmc.getSkinDir() == SKIN and rtl_wanted())
    if changed:
        xbmc.executebuiltin("Action(reloadkeymaps)")
        log("right to left keys %s" % ("on" if rtl_wanted() else "off"))
    lang = xbmc.getInfoLabel("System.Language")
    off = "off" if xbmc.getCondVisibility("Skin.HasSetting(masterwork.rtl.off)") else "on"
    xbmc.executebuiltin("SetProperty(masterwork.rtl.keys,%s%s,home)" % (lang, off))


def read(path):
    if not xbmcvfs.exists(path):
        return None
    with xbmcvfs.File(path) as fh:
        return fh.read()


def sync(path, text, wanted):
    """Make the keymap file exist with this text (wanted) or not exist. True when something changed."""
    have = read(path)
    if wanted and have != text:
        xbmcvfs.mkdirs(DIR)
        with xbmcvfs.File(path, "w") as fh:
            fh.write(text)
        return True
    if not wanted and have is not None:
        xbmcvfs.delete(path)
        return True
    return False


ALL = (PATH, OK_PATH, HOME_PATH, TOUCH_PATH, CTX_PATH, RTL_PATH)


def remove_all():
    """3.0.4 (#37): another skin is chosen - take MasterWork's keymaps away, so that skin has Kodi's normal keys again."""
    gone = [p for p in ALL if sync(p, "", False)]
    if gone:
        xbmc.executebuiltin("Action(reloadkeymaps)")
        log(f"another skin ({xbmc.getSkinDir()}): {len(gone)} MasterWork keymaps removed")
    return bool(gone)


def main():
    if xbmc.getSkinDir() != SKIN:
        remove_all()
        return
    changed = sync(PATH, KEYMAP, xbmc.getInfoLabel("Skin.String(masterwork.backstop)") != "off")
    # OK opens the page first for films / episodes in the Kodi video lists (add-on folders): only when chosen in Skin settings
    ok_wanted = xbmc.getCondVisibility("Skin.HasSetting(masterwork.ok.movie.page) | Skin.HasSetting(masterwork.ok.episode.page)")
    changed = sync(OK_PATH, OK_KEYMAP, ok_wanted) or changed
    # the Home button of the remote goes to the Home screen from every window (switch off: Skin.String(masterwork.homekey) = off)
    changed = sync(HOME_PATH, HOME_KEYMAP, xbmc.getInfoLabel("Skin.String(masterwork.homekey)") != "off") or changed
    changed = sync(TOUCH_PATH, TOUCH_KEYMAP, xbmc.getInfoLabel("Skin.String(masterwork.touchswipe)") != "off") or changed
    changed = sync(CTX_PATH, CTX_KEYMAP, True) or changed
    changed = sync(RTL_PATH, RTL_KEYMAP, rtl_wanted()) or changed
    if changed:
        xbmc.executebuiltin("Action(reloadkeymaps)")
        log("keymaps updated")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "rtl":
        rtl()
    else:
        main()
