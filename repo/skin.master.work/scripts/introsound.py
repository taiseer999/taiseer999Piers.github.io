# -*- coding: utf-8 -*-
"""MasterWork: frame-accurate startup intro synced to intro.wav (single-instance guarded)."""
import time
import xbmc
import xbmcgui
import xbmcvfs

HOME = xbmcgui.Window(10000)
RUN_ID = str(time.monotonic_ns())
HOME.setProperty("masterwork.intro.run", RUN_ID)
HOME.setProperty("masterwork.intro.step", "1")
HOME.setProperty("masterwork.intro.go", "1")

monitor = xbmc.Monitor()
if not xbmc.getCondVisibility("Skin.HasSetting(masterwork.introsound.off)"):
    xbmc.playSFX(xbmcvfs.translatePath("special://skin/media/sounds/intro.wav"), False)

STEPS = (
    (0.440, "0"),
    (0.040, "2"),
    (1.080, "0"),
    (0.040, "3"),
    (1.000, "4"),
    (0.920, "0"),
    (0.040, "5"),
)

aborted = False
for wait_sec, next_step in STEPS:
    if monitor.waitForAbort(wait_sec) or not xbmc.getCondVisibility("Window.IsActive(startup)"):
        aborted = True
        break
    if HOME.getProperty("masterwork.intro.run") != RUN_ID:
        aborted = True
        break
    HOME.setProperty("masterwork.intro.step", next_step)

if (
    not aborted
    and not monitor.waitForAbort(2.440)
    and xbmc.getCondVisibility("Window.IsActive(startup)")
    and HOME.getProperty("masterwork.intro.run") == RUN_ID
):
    xbmc.executebuiltin("CancelAlarm(masterworkintrosafe,true)")
    xbmc.executebuiltin("ReplaceWindow(%s)" % (xbmc.getInfoLabel("System.StartupWindow") or "home"))

if HOME.getProperty("masterwork.intro.run") == RUN_ID:
    HOME.clearProperty("masterwork.intro.go")
    HOME.clearProperty("masterwork.intro.step")
    HOME.clearProperty("masterwork.intro.run")
