"""Observe Kodi's completed seeks and add a cumulative Plex-style display."""
import json
import time

import xbmc
import xbmcgui


HOME = xbmcgui.Window(10000)
PREFIX = 'plexux_seek_'
DISPLAY_TIME = 2.2    # the sum keeps growing while it is shown, like Plex


START_QUIET = 6.0     # the jump to the resume point right after the start is no user seek
_quiet_until = 0.0


def playback_started():
    global _quiet_until
    _quiet_until = time.monotonic() + START_QUIET


def _clock(seconds):
    seconds = max(0, int(round(seconds)))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f'{hours:d}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


class SeekController:
    """Group Kodi's seek notifications without participating in playback control."""

    def __init__(self):
        self._hide_at = 0.0
        self._total = 0
        self._target = 0.0
        self._visible = False
        self._start = 0.0

    def observe(self, data):
        try:
            data = json.loads(data) if isinstance(data, str) else data
        except (TypeError, ValueError):
            return
        # Kodi 22: {'item': ..., 'player': {'seekoffset': ..., 'time': ...}}
        player_data = (data or {}).get('player') or data or {}
        seconds = _seconds(player_data.get('seekoffset'))
        target = _seconds(player_data.get('time'))
        now = time.monotonic()
        # (a resume jump can also arrive before onAVStarted: no key jumps further than the 10 min channel step)
        if not seconds or now < _quiet_until or abs(seconds) > 900:
            return
        player = xbmc.Player()
        try:
            duration = player.getTotalTime()
        except RuntimeError:
            duration = 0

        # the sum is where the picture really is now minus where the series started: Kodi reports the requested
        # offset, which keeps counting past the start/end of the video (3x the 10 min channel step showed -30:00
        # in a 20 min episode)
        target = min(max(target, 0.0), duration) if duration else max(target, 0.0)
        if not self._visible:
            start = target - seconds
            self._start = min(max(start, 0.0), duration) if duration else max(start, 0.0)
        self._total = target - self._start
        self._target = target
        self._hide_at = now + DISPLAY_TIME
        self._visible = True
        if int(round(self._total)):
            HOME.setProperty(PREFIX + 'delta', _delta(self._total))
        else:                                   # back at the start of the series (or clamped at 0:00)
            HOME.clearProperty(PREFIX + 'delta')
        HOME.setProperty(PREFIX + 'time', _clock(target))
        HOME.setProperty(PREFIX + 'percent', f'{100.0 * target / duration:.3f}' if duration else '0')

    def tick(self):
        """Called by the service thread; never touch Kodi GUI state from a worker thread."""
        if self._visible and time.monotonic() >= self._hide_at:
            self._clear_properties()
            self._visible = False

    @staticmethod
    def _clear_properties():
        for name in ('delta', 'time', 'percent'):
            HOME.clearProperty(PREFIX + name)

    def close(self):
        self._clear_properties()
        self._visible = False


def _delta(total):
    """+10 s, +50 s, +1:30, -20 s"""
    s = int(round(total))
    sign, s = ('+' if s >= 0 else '-'), abs(s)
    return f'{sign}{s} s' if s < 60 else f'{sign}{s // 60}:{s % 60:02d}'


def _seconds(value):
    """Convert Kodi's Global.Time object, preserving a negative seek offset."""
    if not isinstance(value, dict):
        return 0.0
    parts = [value.get(name, 0) or 0 for name in ('hours', 'minutes', 'seconds', 'milliseconds')]
    sign = -1 if any(float(part) < 0 for part in parts) else 1
    hours, minutes, seconds, milliseconds = (abs(float(part)) for part in parts)
    return sign * (hours * 3600 + minutes * 60 + seconds + milliseconds / 1000)
