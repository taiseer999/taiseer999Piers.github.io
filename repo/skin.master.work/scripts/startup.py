# -*- coding: utf-8 -*-
"""MasterWork: everything that has to happen once when Kodi starts, in ONE Python start.

    RunScript(special://skin/scripts/startup.py)      from Home.xml, only the first time Home opens

Before this, Home started five or six separate scripts at the same time (key maps, rating logos, the Calendar and
Sport tabs, the helper). Every one of them is its own Python interpreter, and on a small box they all compete with
the video add-on and the widgets that load at that moment. Now the quick jobs run here after each other, and the long-running
helper is started last, in this same interpreter.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import xbmc

from arabic import AR, ar


def log(text):
    xbmc.log(f"[skin.master.work] startup: {text}", xbmc.LOGINFO)


def step(name, func):
    try:
        func()
    except Exception as error:  # noqa: BLE001 - one job must never stop the others
        log(f"{name}: {error}")


def season_page():
    """Kodi skips the seasons of a series with only one season ('Flatten TV show seasons: if only one season'), so
    such a series opened as a bare episode list instead of MasterWork's series page with the season tabs. Set it once
    to 'Never' (you can change it back in Kodi's settings; MasterWork does not ask again)."""
    if xbmc.getCondVisibility("Skin.HasSetting(masterwork.seasontabs.off) | !String.IsEmpty(Skin.String(masterwork.flattenset))"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(50) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(51) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(52) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(591) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(592) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    if xbmc.getCondVisibility("Container.Content(seasons) + Control.IsVisible(593) + Skin.HasSetting(masterwork.seasontabson)"):
        return
    import json
    req = {"jsonrpc": "2.0", "id": 1, "method": "Settings.GetSettingValue", "params": {"setting": "videolibrary.flattentvshows"}}
    value = (json.loads(xbmc.executeJSONRPC(json.dumps(req))).get("result") or {}).get("value")
    if value not in (None, 0):
        req = {"jsonrpc": "2.0", "id": 1, "method": "Settings.SetSettingValue",
               "params": {"setting": "videolibrary.flattentvshows", "value": 0}}
        log(f"flatten seasons {value} -> 0: {xbmc.executeJSONRPC(json.dumps(req))}")
    xbmc.executebuiltin("Skin.SetString(masterwork.flattenset,1)")


# 3.0.32: the player bar of the new style shows by default only the buttons of the example: previous, 10 s back,
# play, 30 s forward, next, subtitles, audio and video settings (stop can be turned on again). The others are turned off once; you can turn them on
# again in the skin settings (buttons of the player bar), MasterWork does not touch them after that.
OSD_EXAMPLE_OFF = ("subsearch", "bookmarks", "sleep", "info", "replay", "intromark", "creditsmark")


def osd_stop_stats():
    """0.75.3, once: the Stop and Statistics buttons are on in the player bar (you can turn them off again)."""
    if _skin("masterwork.osd.stopstats"):
        return
    xbmc.executebuiltin("Skin.Reset(masterwork.osd.hide.stop)")
    xbmc.executebuiltin("Skin.Reset(masterwork.osd.hide.stats)")
    xbmc.executebuiltin("Skin.SetString(masterwork.osd.stopstats,1)", True)
    try:
        import settings
        settings.osd_label()
    except Exception as error:  # noqa: BLE001
        log(f"osd label: {error}")


def osd_glass():
    """0.76.0, once: the player bar of Arctic Fuse 3's Glass player starts its right-hand buttons with Info."""
    if _skin("masterwork.osd.glass"):
        return
    xbmc.executebuiltin("Skin.Reset(masterwork.osd.hide.info)")
    xbmc.executebuiltin("Skin.SetString(masterwork.osd.glass,1)", True)
    try:
        import settings
        settings.osd_label()
    except Exception as error:  # noqa: BLE001
        log(f"osd label: {error}")


def osd_example():
    if _skin("masterwork.osd.example"):
        return
    for key in OSD_EXAMPLE_OFF:
        xbmc.executebuiltin(f"Skin.SetBool(masterwork.osd.hide.{key})")
    xbmc.executebuiltin("Skin.SetString(masterwork.osd.example,1)")
    try:
        import settings
        settings.osd_label()
    except Exception as error:  # noqa: BLE001
        log(f"osd label: {error}")
    log("player bar: buttons of the example (" + ", ".join(OSD_EXAMPLE_OFF) + " turned off once)")


MASTERWORK_COMPONENTS = ("skin.master.work",)


def fresh_icons():
    """Kodi keeps a copy of every add-on icon and only looks at the file again after a day, so a new icon showed in
    the info window but not in the lists. After an update of a MasterWork add-on, its old copies are thrown away."""
    import json

    def rpc(method, params):
        return json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))
    for addon in MASTERWORK_COMPONENTS:
        version = xbmc.getInfoLabel(f"System.AddonVersion({addon})")
        key = f"masterwork.iconver.{addon}"
        if not version or xbmc.getInfoLabel(f"Skin.String({key})") == version:
            continue
        found = (rpc("Textures.GetTextures", {"properties": ["url"], "filter": {"field": "url", "operator": "contains",
                                                                                "value": f"/addons/{addon}/"}})
                 .get("result") or {}).get("textures") or []
        gone = 0
        for tex in found:
            if any(tex.get("url", "").lower().endswith(name) for name in ("icon.png", "fanart.jpg", "fanart.png")):
                rpc("Textures.RemoveTexture", {"textureid": tex["textureid"]})
                gone += 1
        log(f"{addon} {version}: {gone} old icon copies removed")
        xbmc.executebuiltin(f"Skin.SetString({key},{version})")


def _skin(key):
    return xbmc.getInfoLabel(f"Skin.String({key})")


def first_start():
    """A new installation: the one-time jobs one after the other (they used to start as six scripts at the same time
    from Home, which made small boxes hang). Returns True when the skin reloads for the light mode."""
    import settings
    if not _skin("masterwork.lite.checked"):
        step("light mode check", settings.lite_check)
    if not _skin("masterwork.migrated"):
        xbmc.executebuiltin('Skin.SetString(masterwork.migrated,"1")', True)
        if _skin("masterwork.menu.version"):
            step("settings", settings.sync)
    if not _skin("masterwork.tv.groupedseasons.init"):
        xbmc.executebuiltin("RunScript(special://skin/scripts/settings.py,groupedseasons_sync)")
        xbmc.executebuiltin('Skin.SetString(masterwork.tv.groupedseasons.init,"1")', True)
    if not _skin("masterwork.defaults.v2"):
        xbmc.executebuiltin("Skin.SetBool(masterwork.lazy.off)")
        xbmc.executebuiltin("Skin.Reset(masterwork.focus.calm)")
        if not _skin("masterwork.menubar.corner"):
            xbmc.executebuiltin("Skin.SetString(masterwork.menubar.corner,top)")   # 0.75.8: the bar at the top
        xbmc.executebuiltin("Skin.SetBool(masterwork.discart.off)")
        xbmc.executebuiltin("Skin.Reset(masterwork.scores.rings)")
        xbmc.executebuiltin("Skin.SetBool(masterwork.season.off)")
        xbmc.executebuiltin("Skin.Reset(masterwork.tint.off)")
        xbmc.executebuiltin("Skin.SetBool(masterwork.fullbackdrop)")
        xbmc.executebuiltin("Skin.SetBool(masterwork.fulldate)")
        xbmc.executebuiltin("Skin.SetBool(masterwork.ring.thick)")
        xbmc.executebuiltin("Skin.SetBool(masterwork.studio.coloured)")
        xbmc.executebuiltin("RunScript(special://skin/scripts/settings.py,selectaction_sync)")
        xbmc.executebuiltin('Skin.SetString(masterwork.defaults.v2,"1")', True)
    if not _skin("masterwork.menu.version"):
        import menu
        step("menu", menu.init)
    elif not _skin("masterwork.addonw4"):
        import menu
        step("add-ons row", menu.addons_once)
    step("default widgets", lambda: __import__("menu").ensure_rows())
    if not _skin("masterwork.deadlists"):
        import menu
        step("lists that are gone", menu.dead_lists_once)
    if not _skin("masterwork.ablivetab"):
        import menu
        step("AB Live tab", menu.ablive_once)
    # The video add-on's row conversion is no longer needed (skin handles its own rows)
    if not _skin("masterwork.searchtab") and _skin("masterwork.menu.version"):
        step("search tab", lambda: None)
        xbmc.executebuiltin('Skin.SetString(masterwork.searchtab,"1")', True)
    lite = xbmc.getCondVisibility("Skin.HasSetting(masterwork.lite)")
    if lite != bool(_skin("masterwork.lite.built")):
        step("light mode", settings.lite_build)      # reloads the skin: Home starts this script again
        return True
    return False


def cw_notice():
    """2.1.4: the Continue watching row from the library is no longer put on the Films and Series tabs by itself. Tell
    people who used MasterWork before, once, how to add it themselves as a widget. A new installation gets no message."""
    import threading

    def show():
        import xbmcgui
        mon = xbmc.Monitor()
        mon.waitForAbort(6)                                 # let Home appear first
        for _ in range(600):                                # then wait until Home is on top, without a dialog
            if xbmc.getCondVisibility("Window.IsActive(home) + !System.HasModalDialog + !System.HasVisibleModalDialog") \
                    or mon.waitForAbort(1):
                break
        if mon.abortRequested():
            return
        nl = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
        if nl:
            head, text = "MasterWork: Verder kijken", (
                "De rij [B]Verder kijken[/B] uit je bibliotheek staat niet meer vanzelf op de tabbladen Films en Series.[CR][CR]"
                "Wil je hem terug? Zet hem als widget: Menu en widgets > kies het tabblad > Widgets op deze tab > "
                "Kodi-bibliotheek > [B]Films die je kijkt[/B], [B]Series die je kijkt[/B] of [B]Afleveringen die je kijkt[/B].")
        elif AR:
            head, text = ar("MasterWork: Continue watching"), (
                "لم يعد صف [B]متابعة المشاهدة[/B] من مكتبتك يوضع تلقائيًا في تبويبي الأفلام والمسلسلات.[CR][CR]"
                "لإعادته أضفه كودجة: القائمة والودجات > اختر التبويب > ودجات هذا التبويب > مكتبة كودي > "
                "[B]أفلام قيد المشاهدة[/B] أو [B]مسلسلات قيد المشاهدة[/B] أو [B]حلقات قيد المشاهدة[/B].")
        else:
            head, text = "MasterWork: Continue watching", (
                "The [B]Continue watching[/B] row from your library is no longer put on the Films and Series tabs by itself.[CR][CR]"
                "Want it back? Add it as a widget: Menu and widgets > choose the tab > Widgets on this tab > "
                "Kodi library > [B]Movies in progress[/B], [B]Shows in progress[/B] or [B]Episodes in progress[/B].")
        xbmcgui.Dialog().ok(head, text)

    if _skin("masterwork.notice.cw214"):
        return
    xbmc.executebuiltin('Skin.SetString(masterwork.notice.cw214,"1")')
    if _skin("masterwork.setup.done"):                          # used MasterWork before this version
        threading.Thread(target=show, daemon=True).start()


def touch_screen():
    """2.1.39 (#30): is this a touch screen (phone or tablet)? Kodi has no condition for it, so MasterWork looks once per
    start. iPhone/iPad: yes. Android (2.1.40, the first look only knew /system and missed phones that keep the list in
    /vendor, like Samsung): the device type Android gives (ro.build.characteristics: phone, tablet or tv), then the
    feature lists of every partition (handheld/tablet = touch, TV/leanback = not). Skin.HasSetting(masterwork.touch) then
    shows the Options button in the lists."""
    import os
    import subprocess
    cond = xbmc.getCondVisibility
    touch, why = False, "not Android or iOS"
    if cond("System.Platform.IOS"):
        touch, why = True, "iOS"
    elif cond("System.Platform.Android"):
        kind = ""
        for exe in ("/system/bin/getprop", "getprop"):
            try:
                kind = subprocess.run([exe, "ro.build.characteristics"], capture_output=True, text=True, timeout=3).stdout.strip().lower()
                break
            except Exception:  # noqa: BLE001
                continue
        files = set()
        for part in ("/system", "/vendor", "/product", "/odm", "/system_ext"):
            try:
                files.update(os.listdir(part + "/etc/permissions"))
            except OSError:
                pass
        tv = "tv" in kind.split(",") or bool(files & {"tv_core_hardware.xml", "android.software.leanback.xml", "android.software.leanback_only.xml"})
        hand = bool({"phone", "tablet"} & set(kind.split(","))) or bool(files & {"handheld_core_hardware.xml", "tablet_core_hardware.xml"})
        touch = hand and not tv
        why = f"Android type '{kind or '-'}', handheld={hand}, tv={tv}, {len(files)} feature files"
    if touch != bool(cond("Skin.HasSetting(masterwork.touch)")):
        xbmc.executebuiltin("Skin.SetBool(masterwork.touch)" if touch else "Skin.Reset(masterwork.touch)")
    log(f"touch screen: {touch} ({why})")


def saver_keymap():
    """3.0.8: MasterWork Screensaver 1.2.2 makes OK 'Mute' while it runs (to know OK woke it). Should Kodi have stopped
    during the screensaver, that small keymap is still there: remove it, or OK would keep muting."""
    import xbmcvfs
    path = "special://profile/keymaps/masterwork_saver_ok.xml"
    if xbmcvfs.exists(path) and not xbmc.getCondVisibility("System.ScreenSaverActive"):
        xbmcvfs.delete(path)
        xbmc.executebuiltin("Action(reloadkeymaps)")
        log("removed the screensaver's OK keymap")


def run():
    # 2.1.49: the context menu (DialogContextMenu.xml) shows the video add-on's library options itself, at the top;
    # this tells the add-on to hide its own copies, which Kodi would put at the bottom
    xbmc.executebuiltin("SetProperty(masterwork.skin.libctx,1,home)")
    xbmc.executebuiltin("SetProperty(masterwork.skin.libctx.all,1,home)")   # 2.1.50: all its other library options too
    step("touch screen", touch_screen)
    step("screensaver keymap", saver_keymap)
    if first_start():
        return
    if not _skin("masterwork.setup.done") and not xbmc.getInfoLabel("Window(home).Property(masterwork.setup.shown)"):
        xbmc.executebuiltin("RunScript(special://skin/scripts/setup.py,first)")
    step("season page", season_page)
    step("player bar buttons", osd_example)
    step("stop and statistics buttons", osd_stop_stats)
    step("glass player bar", osd_glass)
    step("fresh icons", fresh_icons)
    step("keymap", lambda: __import__("keymap").main())
    step("logos", lambda: __import__("settings").scan_logos())
    # calendar tab removed — agenda.py deleted
    if xbmc.getCondVisibility("Pvr.HasTVChannels"):
        step("sport tab", lambda: __import__("sport").ensure_tab())
    step("continue watching notice", cw_notice)
    step("start focus", lambda: __import__("homefocus").start())
    import helper
    helper.run()                                     # keeps running until Kodi stops or the skin is updated


if __name__ == "__main__":
    run()
