# -*- coding: utf-8 -*-
"""MasterWork: horizontal text scroll-delay monitor.

Controls when horizontal scrolling labels begin scrolling based on a configurable
delay (3, 5, 7, or 10 seconds). After the delay elapses (and no content change
occurs), HOME.setProperty("masterwork.scroll.ready", "true") is set so that
<visible> conditions on scrolling labels can take effect.
"""
import time

import xbmc
import xbmcgui

HOME = xbmcgui.Window(10000)


def log(text):
    xbmc.log(f"[skin.master.work] scroll_delay: {text}", xbmc.LOGINFO)


class ScrollDelayMonitor:
    """Track window/view/content changes, enforce a configurable delay before scroll-ready."""

    def __init__(self):
        self.delay = 3.0  # default 3 seconds
        self._since = 0.0
        self._last_window = ""
        self._last_viewmode = ""
        self._last_dbid = ""
        self._last_label = ""
        self._ready = False

    def _read_delay(self):
        """Read Skin.String(masterwork.scroll.delay) and return delay in seconds."""
        raw = xbmc.getInfoLabel("Skin.String(masterwork.scroll.delay)")
        try:
            val = int(raw)
            if val in (3, 5, 7, 10):
                return val
        except (ValueError, TypeError):
            pass
        return 3

    def _content_key(self):
        """Build a unique key for the currently visible content."""
        try:
            title = xbmc.getInfoLabel("ListItem.Label")
        except Exception:
            title = ""
        if not title:
            return ""
        try:
            view = xbmc.getInfoLabel("Container.Viewmode") or ""
        except Exception:
            view = ""
        return f"{view}|{title}"

    def tick(self):
        """Call once per loop iteration (1 Hz)."""
        current_delay = self._read_delay()
        if abs(current_delay - self.delay) > 0.1:
            log(f"delay changed: {self.delay} -> {current_delay}")
            self.delay = current_delay

        content = self._content_key()

        if content != self._last_label:
            # Content changed (or first tick) — reset the timer
            self._since = time.time()
            self._ready = False
            HOME.setProperty("masterwork.scroll.ready", "false")

        self._last_label = content

        if not self._ready:
            elapsed = time.time() - self._since
            if self._since == 0.0:
                self._since = time.time()
                elapsed = 0

            effective_delay = {3: 2.0, 5: 3.5, 7: 5.0, 10: 7.0}.get(int(self.delay), 2.0)
            if elapsed >= effective_delay:
                self._ready = True
                HOME.setProperty("masterwork.scroll.ready", "true")
                log(f"scroll ready after {elapsed:.1f}s (delay={self.delay})")

        return True

    def fast_loop(self, monitor, stop):
        """Run tick() in a tight loop (0.15 s) until the stop event fires."""
        while not stop.is_set() and not monitor.abortRequested():
            self.tick()
            stop.wait(0.15)


def run():
    """Entry point — create a singleton monitor instance."""
    monitor = ScrollDelayMonitor()
    log(f"started (default delay={monitor.delay}s)")
    # The monitor is meant to be called from helper.py's fast loop via
    # scroll_monitor.tick() — this run() is provided for standalone testing.
    return monitor


if __name__ == "__main__":
    m = run()
    while not xbmc.getCondVisibility("Window.IsVisible(home)"):
        xbmc.sleep(1000)
    m._since = time.time()
    while True:
        m.tick()
        xbmc.sleep(1000)
