"""Plex-like playback extras: previous / next episode and the "Up Next" card with a countdown.

The card appears where Plex shows it: at the final credits marker of the episode (Plex markers from PMS),
without a marker shortly before the end. When the countdown runs out (or on OK) the next episode starts out of
the running one - no stop, no detail page in between: the detail page's waiting screen (WaitScreen) covers the
moment Kodi stops the old episode and dissolves into the new one. The card also has "Skip credits" (to the
marker's end, or straight on when the credits run to the end).
Everything else Plex marks (intro, commercials, the credits of a film or of the last episode) gets one matching
button, SkipCard. PlexKodiConnect's own buttons stay away for every video PlexUX has loaded (addonpatch
'pkc-plexux-markers'); they only come back when loading failed or the helper is not running.

Kodi calls the xbmc.Player callbacks and tick() on the service thread: nothing here blocks it. JSON-RPC,
PMS requests, starting an episode and the card (a modal dialog) run on worker threads.
"""
import math
import os
import threading
import time
from collections import namedtuple

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import artwork, options, ops, plex, seek
from resources.lib import strings as S
from resources.lib.actions import jsonrpc, log, page_open

HOME = xbmcgui.Window(10000)
COUNTDOWN = 10          # seconds on a card before it acts (setting 'countdown')
LEAD_NO_MARKER = 25     # without a credits marker the card appears this long before the end
MIN_DURATION = 300      # no card for clips
WAIT_XML = 'script-plexux-wait.xml'
SWITCH_GRACE = 30       # a detail page hidden behind the video keeps waiting this long for the next episode
WATCHED_AT = 0.9        # Kodi and PKC count an episode as watched from 90 %
EP_PROPS = ['season', 'episode', 'title', 'file']
ACTION_STOP = 13
ACTION_LEFT, ACTION_RIGHT, ACTION_UP, ACTION_DOWN = 1, 2, 3, 4
INTRO, CREDITS, COMMERCIAL = 'intro', 'credits', 'commercial'
Skip = namedtuple('Skip', 'start end kind')          # seconds
REFRESH = 'videoplayer.adjustrefreshrate'
REFRESH_OFF, REFRESH_ALWAYS, REFRESH_ON_START_STOP, REFRESH_ON_START = 0, 1, 2, 3
SUBMENUS ='[' + ' | '.join(f'Window.IsActive({w})' for w in (
    'osdsubtitlesettings', 'osdaudiosettings', 'osdvideosettings', 'osdcmssettings', 'videobookmarks', 'selectdialog',
    'sliderdialog', 'subtitlesearch', 'yesnodialog', 'playerprocessinfo')) + ']'


LET_GO = 5              # seconds
IN_PLACE = 'plexux_in_place'   # Home property: the detail page is back and filled after playback
PLAYER_LOGO = 'TMDbHelper.Player.CropImage'       # where Arctic Fuse's player controls look for the title logo


def title_logo(item):
    """The logo for the player controls, without its empty border (made by the rows already, see artwork.py)."""
    url = ops.plain_url((item.get('art') or {}).get('clearlogo'))
    artwork.make([(artwork.LOGO, url)])
    HOME.setProperty(PLAYER_LOGO, artwork.ready(artwork.LOGO, url) or url)


def _props(**values):
    for name, value in values.items():
        if value:
            HOME.setProperty('plexux_' + name, str(value))
        else:
            HOME.clearProperty('plexux_' + name)


def publish_strings():
    """Labels of the player skin files (DialogSeekBar.xml / VideoOSD.xml live in Arctic Fuse, not in the add-on,
    and $ADDON[] strings stay cached until Kodi restarts)."""
    _props(s_endsat=S.get(S.ENDS_AT, '').strip(), s_back10=S.get(S.BACK_10), s_fwd10=S.get(S.FORWARD_10),
           s_playpause=S.get(S.PLAY_PAUSE), s_subs=S.get(S.SUBTITLES), s_audio=S.get(S.AUDIO),
           s_settings=S.get(S.PLAYER_SETTINGS), s_off=S.get(S.OFF), s_scrub=S.get(S.SCRUB_HINT), s_upcoming=S.get(S.UPCOMING),
           s_stop=S.get(S.STOP), s_info=S.get(S.INFORMATION), s_chapters=S.get(S.CHAPTERS), s_stats=S.get(S.STATISTICS),
           s_hades=S.get(S.HADES), s_ppi=S.get(S.PPI), s_disc=S.get(S.DISC_MENU), s_normal=S.get(S.NORMAL_PLAYER),
           s_subnext=S.get(S.SUB_NEXT), s_sublook=S.get(S.SUB_LOOK), s_subsync=S.get(S.SUB_SYNC),
           s_buffer=S.get(S.BUFFERING))


def switching():
    """True while the next / previous episode is being started (the fullscreen video may close meanwhile)."""
    until = HOME.getProperty('plexux_switching')
    try:
        return bool(until) and time.time() < float(until)
    except ValueError:
        return False


def _hold_file():
    return os.path.join(plex.xbmcvfs_path('special://profile/addon_data/script.plexux.helper/'), 'refresh_hold')


def hold_refresh_rate():
    """With 'on start/stop' Kodi puts the TV back to the GUI's refresh rate when the old episode stops and to the
    video's when the next one starts: two HDMI resyncs (black, artwork reloaded) behind the waiting screen.
    'On start' keeps the old episode's rate through the stop; the next start switches only to a different rate.
    ('Off' does not: the fullscreen video closing still returns to the GUI rate, and the next episode then played
    at 60 Hz.) The original setting is restored after the transition, including a crash recovery on service
    startup. 'Always' switches back at a stop as well and is held the same way."""
    setting = jsonrpc('Settings.GetSettingValue', setting=REFRESH).get('value')
    if setting not in (REFRESH_ALWAYS, REFRESH_ON_START_STOP):
        return
    with open(_hold_file(), 'w') as stream:   # a crash meanwhile: the next service start puts it back
        stream.write(str(setting))
    jsonrpc('Settings.SetSettingValue', setting=REFRESH, value=REFRESH_ON_START)
    log(f'episode switch refresh adjustment {setting} -> {REFRESH_ON_START}')


def release_refresh_rate():
    try:
        with open(_hold_file()) as stream:
            value = int(stream.read())
    except (OSError, ValueError):
        return
    jsonrpc('Settings.SetSettingValue', setting=REFRESH, value=value)
    ops.remember_given_back('refresh', REFRESH, value)
    try:
        os.remove(_hold_file())
    except FileNotFoundError:                 # shutdown and the switch worker can both finish
        pass


def tv_resync():
    """Kodi's 'delay after change of refresh rate' (s): it holds the picture back for the TV that long after a
    switch and loads the GUI's artwork again only then."""
    return (jsonrpc('Settings.GetSettingValue', setting='videoscreen.delayrefreshchange').get('value') or 0) / 10


def switch_back_coming(gui_mode, video_mode=''):
    """The video's end returns the TV to the menu's mode (video_mode: the mode it played at, else the current)."""
    if not gui_mode or (video_mode or xbmc.getInfoLabel('System.ScreenMode')) == gui_mode:
        return False
    return jsonrpc('Settings.GetSettingValue', setting=REFRESH).get('value') in (REFRESH_ALWAYS, REFRESH_ON_START_STOP)


def last_episode():
    """Kodi id of the episode played last (a detail page follows it after auto-play)."""
    value = HOME.getProperty('plexux_last_episode')
    return int(value) if value.isdigit() else None


def ep_label(ep):
    return f"S{ep['season']} · E{ep['episode']}  —  {ep.get('title', '')}"


def playback_markers(file_path):
    """([Skip], start of the final credits, their end) in seconds, from one Plex metadata response. The final credits
    are not among the skips: before a next episode they belong to the Up Next card."""
    rk = plex.plex_id(file_path)
    if not rk:
        return [], None, None
    md = plex.metadata(rk)
    valid = []
    for marker in md.get('Marker') or []:
        try:
            start, end = float(marker['startTimeOffset']) / 1000, float(marker['endTimeOffset']) / 1000
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= start < end and marker.get('type') in (INTRO, CREDITS, COMMERCIAL):
            valid.append((Skip(start, end, marker['type']), marker.get('final')))
    credits = [entry for entry in valid if entry[0].kind == CREDITS]
    final = next((s for s, is_final in credits if is_final), credits[-1][0] if credits else None)
    skips = [s for s, _ in valid if s != final]
    return (skips, final.start, final.end) if final else (skips, None, None)


def wanted(kind):
    """How a marker is offered: options.AUTO / BUTTON / OFF. Credits never skip by themselves: nothing follows."""
    if kind == CREDITS:
        return options.BUTTON if options.flag('skip_credits', True) else options.OFF
    return options.number('skip_intro' if kind == INTRO else 'skip_commercial', options.AUTO)


def countdown_seconds():
    return max(3, options.number('countdown', COUNTDOWN))


_osd_since = None


def on_pause():
    """Like Plex: pausing in fullscreen brings up the controls (they stay while paused; Back hides everything and
    leaves the paused picture alone - the seek bar no longer shows just because the video is paused)."""
    if xbmc.getCondVisibility('Window.IsActive(fullscreenvideo) + !Window.IsActive(videoosd) + Player.HasVideo'):
        xbmc.executebuiltin('ActivateWindow(videoosd)')


def osd_tick():
    """Plex hides the playback controls after a few seconds without input (Arctic Fuse's own timer belonged to
    its replaced VideoOSD.xml). Called by the service loop. Counts from the opening too: Kodi resets its idle
    timer only after some inputs have been handled, so idle time alone closed the controls right away."""
    global _osd_since
    if not xbmc.getCondVisibility('Window.IsActive(videoosd)'):
        _osd_since = None
        return
    now = time.monotonic()
    _osd_since = _osd_since or now
    seconds = xbmc.getInfoLabel('Skin.String(OSD_Timeout)')
    seconds = int(seconds) if seconds.isdigit() and int(seconds) > 0 else 5
    # not while a settings / track menu opened from the controls is up (videoosd itself is modal and the seek bar
    # is on top of it, so Window.IsTopMost / System.HasActiveModalDialog don't tell)
    # track picker (tracks.py) open over the controls, or paused (like Plex they stay until Back)
    if HOME.getProperty('plexux_tracks_open') or xbmc.getCondVisibility('Player.Paused'):
        _osd_since = now
        return
    if now - _osd_since >= seconds and xbmc.getCondVisibility(f'System.IdleTime({seconds}) + !{SUBMENUS}'):
        xbmc.executebuiltin('Dialog.Close(videoosd)')
        _osd_since = None


class Playback(xbmc.Player):
    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._switch_lock = threading.Lock()
        self._token = 0
        self._session = 0
        self._switch_target = None
        self.current = self.prev = self.next = self.show = None
        self.following = []                   # this episode and the ones after it (upcoming.py)
        self.card_at = self.credits_end = None
        self.card_open = False
        self.skips = []
        self.skip_open = False
        self.skips_done = set()
        self.item = None                      # (dbtype, id) of what plays
        self.dismissed = False
        self.end_reason = None
        self._started = threading.Event()     # set by onAVStarted: the episode switched to is running
        # a previous service instance may have left its state (PKC would keep hiding its credits button)
        _props(prev_id='', next_id='', prev_label='', next_label='', markers='', switching='')
        release_refresh_rate()
        ops.release_audio_language(force=True)
        for name in ('refresh', 'audio'):    # given back before a crash, but Kodi never saved it
            ops.restore_given_back(name)
        if self.isPlayingVideo():             # (re)started during playback, e.g. add-on update
            self.onAVStarted()

    # ---------------- Kodi callbacks
    def onPlayBackStarted(self):
        threading.Thread(target=ops.stop_cancelled, args=(5,), daemon=True).start()

    def onAVStarted(self):
        seek.playback_started()
        HOME.clearProperty('plexux_version')     # the choice of a file was for this start (versions.py)
        with self._lock:
            self._token += 1
            self._session += 1
            token = self._token
            self.end_reason = None
            self.skips = []
            self.skips_done = set()
            self.item = None
            self.current = self.prev = self.next = self.show = None
            self.card_at = None
            # PKC must not show or auto-skip anything before this worker has read the same markers.
            # _load clears this provisional ownership on failure; shutdown clears it too.
            _props(prev_id='', next_id='', prev_label='', next_label='', markers='pending')
        if not self._switch_lock.locked():
            HOME.clearProperty('plexux_switching')   # discard a previous video's card deadline
            self._started.set()
        threading.Thread(target=self._load, args=(token,), daemon=True).start()

    def onPlayBackEnded(self):
        self._ended('ended')

    def onPlayBackStopped(self):
        self._ended('stopped')

    def onPlayBackError(self):
        self._ended('stopped')

    def _ended(self, reason):
        with self._lock:
            self._token += 1
            self.end_reason = reason
            self.current = self.prev = self.next = self.show = None
            self.card_at = None
            self.skips = []
        _props(prev_id='', next_id='', prev_label='', next_label='', left='', markers='')
        HOME.clearProperty(PLAYER_LOGO)
        ops.release_audio_language()          # only a start that never got going (the old episode's stop keeps it)

    # ---------------- what is playing
    def _load(self, token):
        try:
            players = jsonrpc('Player.GetActivePlayers') or []
            pid = next((p['playerid'] for p in players if p.get('type') == 'video'), None)
            item = jsonrpc('Player.GetItem', playerid=pid, properties=['tvshowid', 'season', 'episode', 'file']).get('item') \
                if pid is not None else {}
            ops.release_audio_language((item.get('type'), item.get('id')))   # its audio track is open now
            with self._lock:
                if token != self._token:
                    return
                if self._switch_target and item.get('type') == 'episode' and item.get('id') == self._switch_target:
                    self._started.set()
            if item.get('type') not in ('movie', 'episode') or not item.get('id'):
                return
            if item['type'] == 'movie':
                movie = ops.get('movie', item['id'], ['file', 'art'])
                threading.Thread(target=title_logo, args=(movie,), daemon=True).start()
                skips, at, credits_end = playback_markers(movie.get('file'))
                with self._lock:
                    if token == self._token:
                        self.item = ('movie', item['id'])
                        self.skips = skips + ([Skip(at, credits_end, CREDITS)] if at is not None else [])
                        _props(markers='1')
                return
            if item.get('tvshowid', -1) < 0:
                return
            eps = [e for e in ops.episodes(item['tvshowid'], properties=EP_PROPS)
                   if (e['season'] > 0) == (item['season'] > 0)]   # specials only among specials
            eps.sort(key=lambda e: (e['season'], e['episode']))
            idx = next((i for i, e in enumerate(eps) if e['episodeid'] == item['id']), None)
            if idx is None:
                return
            cur = eps[idx]
            prev = eps[idx - 1] if idx > 0 else None
            nxt = eps[idx + 1] if idx + 1 < len(eps) else None
            skips, at, credits_end = playback_markers(cur.get('file'))
            if not nxt or options.number('up_next', options.AUTO) == options.OFF:
                # nothing follows: the final credits are one more thing to skip
                skips += [Skip(at, credits_end, CREDITS)] if at is not None else []
                at = credits_end = None
            show = ops.get('tvshow', item['tvshowid'], ['title', 'art'])   # for the waiting screen
            threading.Thread(target=title_logo, args=(show,), daemon=True).start()
        except Exception as exc:
            log(f'playback info failed: {exc!r}', xbmc.LOGWARNING)
            return
        finally:
            with self._lock:
                if token == self._token and HOME.getProperty('plexux_markers') == 'pending':
                    HOME.clearProperty('plexux_markers')
        with self._lock:
            if token != self._token:          # stopped or switched meanwhile
                return
            self.current, self.prev, self.next, self.show = cur, prev, nxt, show
            self.card_at, self.credits_end, self.dismissed = at, credits_end, False
            self.skips, self.item = skips, ('episode', cur['episodeid'])
            from resources.lib import upcoming   # it reads the library's store, which this module does not need
            self.following = eps[idx:]
            _props(last_episode=cur['episodeid'], prev_id=prev and prev['episodeid'], next_id=nxt and nxt['episodeid'],
                   prev_label=prev and f'{S.get(S.PREV_EPISODE)}:  {ep_label(prev)}',
                   next_label=nxt and f'{S.get(S.NEXT_EPISODE)}:  {ep_label(nxt)}',
                   left=nxt and upcoming.left_text(self.following, short=True), markers='1')
        log(f"playing episode {cur['episodeid']} (prev {prev and prev['episodeid']}, next {nxt and nxt['episodeid']}, "
            f"credits {at})")

    def shutdown(self):
        with self._lock:
            self._session += 1
            self._token += 1
        _props(prev_id='', next_id='', prev_label='', next_label='', markers='', switching='')
        release_refresh_rate()
        ops.release_audio_language(force=True)

    # ---------------- the card
    def tick(self):
        """Service loop (4 Hz): open the card when the credits start."""
        with self._lock:
            nxt, at, dismissed, card_open = self.next, self.card_at, self.dismissed, self.card_open
            session = self._session
        if card_open or self._switch_lock.locked() or not self.isPlayingVideo():
            return                            # (getTime() without a video logs an EXCEPTION, 4x a second)
        try:
            t, total = self.getTime(), self.getTotalTime()
        except RuntimeError:
            return
        # an open track or episode list, or the controls: the button comes once they are closed
        busy = bool(HOME.getProperty('plexux_tracks_open'))
        with self._lock:
            for marker in self.skips:
                if t < marker.start - 3:
                    self.skips_done.discard(marker)      # wound back: offer it again
                if (marker.start <= t < marker.end - 1 and marker not in self.skips_done and not self.skip_open
                        and not busy and not xbmc.getCondVisibility(f'Window.IsActive(videoosd) | {SUBMENUS}')):
                    if wanted(marker.kind) == options.OFF or marker.kind == CREDITS and total < MIN_DURATION:
                        self.skips_done.add(marker)
                        continue
                    self.skip_open = True
                    threading.Thread(target=self._skip, args=(marker, self._session), daemon=True).start()
                    return
        if not nxt or self.skip_open or busy or total < MIN_DURATION:
            return
        if options.number('up_next', options.AUTO) == options.OFF:
            return
        start = at if at and at < total - 1 else total - LEAD_NO_MARKER
        if t < start - 3:
            if dismissed:                     # seeked back before the credits: offer it again, like Plex
                with self._lock:
                    self.dismissed = False
            return
        if dismissed or t < start or t >= total - 1.5 or xbmc.getCondVisibility(SUBMENUS):
            return
        with self._lock:
            if session != self._session or self._switch_lock.locked():
                return
            self.card_open = True
        threading.Thread(target=self._card, args=(nxt, total - t, session), daemon=True).start()

    def _skip(self, marker, session):
        try:
            card = SkipCard('script-plexux-skip.xml', xbmcaddon.Addon().getAddonInfo('path'), 'default', '1080i',
                            player=self, marker=marker, session=session, auto=wanted(marker.kind) == options.AUTO)
            card.doModal()
            let_go(card)
            if card.result == 'skip' and session == self._session and not self._switch_lock.locked():
                self._skip_now(marker, session)
        except Exception as exc:
            log(f'skip card failed: {exc!r}', xbmc.LOGERROR)
            if session == self._session:
                HOME.clearProperty('plexux_markers')     # allow PKC to take over
        finally:
            with self._lock:
                self.skip_open = False
                if session == self._session:
                    self.skips_done.add(marker)

    def _skip_now(self, marker, session):
        try:
            position, total = self.getTime(), self.getTotalTime()
            with self._lock:
                if (session != self._session or self._switch_lock.locked() or not self.isPlayingVideo()
                        or not marker.start <= position < marker.end - 1):
                    return
                if marker.kind != CREDITS or not total or marker.end < total - 3:
                    self.seekTime(marker.end)
                    return
                item = self.item
        except RuntimeError:
            return
        # credits up to the very end with nothing after them: done, back to where it was started from
        log(f'credits skipped: {item} finished at {position:.0f}/{total:.0f}')
        if item and position / total < WATCHED_AT:
            threading.Timer(6, ops.set_watched, args=(*item, True)).start()     # after the stop was saved
        xbmc.executebuiltin('NotifyAll(plexux,stop)')

    def _card(self, nxt, left, session):
        with self._lock:
            if session != self._session:
                self.card_open = False
                return
        # the detail page waiting behind the video must not come back when this episode ends during the countdown
        HOME.setProperty('plexux_switching', str(time.time() + left + countdown_seconds() + SWITCH_GRACE))
        xbmc.executebuiltin('Dialog.Close(videoosd)')
        result = None
        try:
            card = UpNextCard('script-plexux-upnext.xml', xbmcaddon.Addon().getAddonInfo('path'), 'default', '1080i',
                              episode=nxt, player=self, session=session)
            card.doModal()
            result = card.result
            let_go(card)
        except Exception as exc:
            log(f'up next card failed: {exc!r}', xbmc.LOGERROR)
        with self._lock:
            self.card_open = False
            if session != self._session:
                return                       # a newer video owns the state now
            self.dismissed = True             # no second card for this episode (until seeking back)
        if self._switch_lock.locked():
            return
        log(f'up next card: {result}')
        if result == 'skip':
            # like PKC's button: to the end of the credits (a scene after them keeps playing, the card is done);
            # credits up to the end: straight on to the next episode
            end = self.credits_end
            try:
                total = self.getTotalTime()
            except RuntimeError:
                total = 0
            with self._lock:
                if session != self._session or self._switch_lock.locked():
                    return
                if end and total and end < total - 3:
                    self.seekTime(end)
                    HOME.clearProperty('plexux_switching')
                    return
            result = 'play'
        if result == 'play':
            self._play('next', target=nxt, from_card=True, session=session)
        elif not self._switch_lock.locked():
            HOME.clearProperty('plexux_switching')

    # ---------------- previous / next
    def play_episode(self, target):
        """Any other episode of the show (upcoming.py), with the same covered switch."""
        with self._lock:
            session = self._session
        threading.Thread(target=self._play, args=('pick', target), kwargs={'session': session}, daemon=True).start()

    def play_neighbour(self, which):
        """OSD buttons / remote skip keys."""
        with self._lock:
            target = self.next if which == 'next' else self.prev
            session = self._session
        if target:
            threading.Thread(target=self._play, args=(which, target), kwargs={'session': session}, daemon=True).start()

    def _play(self, which, target, from_card=False, session=None):
        # OK, countdown and the remote can arrive on different worker threads. Own the entire
        # switch, including PKC's startup passes and the cover, before accepting another one.
        if not self._switch_lock.acquire(blocking=False):
            return
        owned = False
        try:
            if session is not None and session != self._session:
                return
            owned = True
            self._switch_target = target['episodeid']
            self.dismissed = True
            with page_open():                 # PKC's skin reload after the old episode's stop waits for the cover
                self._play_once(which, target, from_card)
        finally:
            try:
                if owned:
                    release_refresh_rate()
            finally:
                if owned:
                    HOME.clearProperty('plexux_switching')
                    self._switch_target = None
                self._switch_lock.release()

    def _play_once(self, which, target, from_card=False):
        with self._lock:
            cur, at = self.current, self.card_at
            source_session = self._session
        try:
            pos, total = self.getTime(), self.getTotalTime()
        except RuntimeError:
            pos = total = 0
        # past the credits start the episode counts as watched (like Plex), even below Kodi's 90 %
        at_credits = which == 'next' and cur and total and (from_card or pos >= (at or total - LEAD_NO_MARKER) - 1)
        mark = bool(at_credits and pos / total < WATCHED_AT)
        HOME.setProperty('plexux_switching', str(time.time() + SWITCH_GRACE))
        log(f"{which} episode {target['episodeid']} from {cur and cur['episodeid']} at {pos:.0f}/{total:.0f}"
            f"{' (mark watched)' if mark else ''}")
        screen = self._cover(target)
        try:
            if source_session != self._session or self.end_reason == 'stopped':
                return                       # external Play/Stop during the fade supersedes this switch
            if self.isPlayingVideo():         # ended by itself: Kodi is back at the GUI rate already
                hold_refresh_rate()
            self._started.clear()
            # the next one resumes where it was left (Plex), the previous one starts from the beginning
            ops.play('episode', target['episodeid'], resume=which != 'prev', cancelled=screen.cancelled)
            if mark:
                # after the old item's stop was saved (Kodi/PKC store a resume point below 90 %)
                threading.Timer(6, ops.set_watched, args=('episode', cur['episodeid'], True)).start()
            self._uncover(screen)
        finally:
            HOME.clearProperty('plexux_waiting')
            screen.close()

    # ---------------- waiting screen around the switch
    def _cover(self, target):
        """Kodi stops the old episode before it starts the new one and closes the fullscreen video meanwhile,
        which showed the hub underneath: put the detail page's waiting screen over the old picture first."""
        with self._lock:
            show = self.show or {}
        art = show.get('art') or {}
        screen = WaitScreen(WAIT_XML, xbmcaddon.Addon().getAddonInfo('path'), 'default', '1080i')
        # local copies from Kodi's cache: remote images vanished for a moment when the video started (ops.local_art)
        screen.fanart, screen.logo = (ops.local_art(ops.plain_url(art.get(k))) for k in ('fanart', 'clearlogo'))
        screen.setProperty('logo', screen.logo)
        screen.setProperty('title', show.get('title', ''))
        screen.setProperty('sub', f"S{target['season']} E{target['episode']}  ·  {target.get('title', '')}")
        screen.setProperty('dark', '')
        screen.mode = xbmc.getInfoLabel('System.ScreenMode')
        HOME.setProperty('plexux_waiting', '1')   # no busy spinner over it (DialogBusy of the skin)
        playing = self.isPlayingVideo()
        screen.setProperty('instant', '' if playing else '1')   # the old episode already ended: cover at once
        threading.Thread(target=screen.doModal, daemon=True).start()
        # Kodi runs the window's callbacks (onInit) only on this thread, the one that created it, and only while
        # it waits through Kodi (waitForAbort / sleep) - a plain Event.wait() held onInit back until its timeout
        mon, end = xbmc.Monitor(), time.time() + 2
        while not screen.shown.is_set() and time.time() < end and not mon.waitForAbort(0.05):
            pass
        if playing:
            mon.waitForAbort(0.5)             # faded in (450 ms) before the old picture goes
        return screen

    def _uncover(self, screen):
        """Dissolve into the new episode once its picture moves (the player runs before the picture does, as on
        the detail page). Another frame rate: the screen turns black when Kodi switches the TV (which shows no
        picture meanwhile), so the new episode fades in after that black, not the waiting screen a second time.
        Never started: the screen goes after SWITCH_GRACE and a detail page behind comes back."""
        mon, end = xbmc.Monitor(), time.time() + SWITCH_GRACE
        switched = False

        def watch_switch():
            nonlocal switched
            if not switched and xbmc.getInfoLabel('System.ScreenMode') not in ('', screen.mode):
                switched = True
                screen.setProperty('dark', '1')
        while not (self._started.is_set() and xbmc.getCondVisibility('Window.IsActive(fullscreenvideo)')):
            watch_switch()
            if HOME.getProperty(ops.CALL_OFF):
                screen.cancelled.set()
            if time.time() > end or screen.cancelled.is_set() or mon.waitForAbort(0.05):
                break
        started = self._started.is_set() and not screen.cancelled.is_set()
        if screen.cancelled.is_set():
            ops.cancel_start('episode', self._switch_target)
            if self.isPlayingVideo():         # the old episode, under the screen
                xbmc.executebuiltin('PlayerControl(Stop)')
        last, moving_since, end = None, None, time.time() + 10
        while started and time.time() < end and not mon.abortRequested():
            if screen.cancelled.is_set() or HOME.getProperty(ops.CALL_OFF):
                started = False               # Back while the new one already runs under the screen
                xbmc.executebuiltin('PlayerControl(Stop)')
                break
            watch_switch()
            try:
                now = self.getTime()
            except RuntimeError:
                break
            if last is not None and now > last:
                moving_since = moving_since or time.time()
                if time.time() - moving_since >= (0.2 if switched else 0.4):
                    break
            last = now
            mon.waitForAbort(0.05)
        release_refresh_rate()
        if not started:
            self._hand_over()
        log(f'switch screen closed ({"playing" if started else "not started"})')
        screen.setProperty('reveal', '1' if started else '')
        screen.close()


    def _hand_over(self):
        """No new episode: the detail page behind comes back with a closing screen that looks like this one. Stay until it
        is there; leaving at once showed the menu, then the page, then its closing screen."""
        try:
            page = time.time() - float(HOME.getProperty('plexux_page_waiting') or 0) < 2
        except ValueError:
            page = False
        HOME.clearProperty(IN_PLACE)
        HOME.clearProperty('plexux_switching')    # the page waits for this
        mon, end = xbmc.Monitor(), time.time() + 3
        while page and time.time() < end and not HOME.getProperty(IN_PLACE) and not mon.waitForAbort(0.05):
            pass


class WaitScreen(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.shown = threading.Event()
        self.fanart = self.logo = ''
        self.mode = ''                        # the TV's mode when it came up (System.ScreenMode)
        self.cancelled = threading.Event()

    def onInit(self):
        self.getControl(960).setImage(self.fanart)
        self.getControl(961).setImage(self.logo)
        self.shown.set()

    def onAction(self, action):
        if action.getId() in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU, ACTION_STOP):
            self.cancelled.set()              # neither the old episode nor the new one goes on (Playback._uncover)


class Card(xbmcgui.WindowXMLDialog):
    """What Up Next and the skip button share: a countdown that pauses with the video and one result."""
    START = 'play'                            # what the countdown does

    def __init__(self, *args, **kwargs):
        self.player = kwargs.get('player')
        self.session = kwargs.get('session', self.player._session)
        self.seconds = countdown_seconds()
        self.auto = kwargs.get('auto', True)
        self.result = None
        self._done = threading.Event()
        self._finish_lock = threading.Lock()

    def _begin(self):
        self.setProperty('auto', '1' if self.auto else '')
        self._show(self.seconds)
        threading.Thread(target=self._countdown, daemon=True).start()

    def _show(self, left):
        self.setProperty('left', str(max(1, math.ceil(left))) if self.auto else '')
        if self.auto:
            try:   # a progress control can't read a number from a window property: set it directly
                self.getControl(20).setPercent(max(0.0, min(100.0, 100.0 - 100.0 * left / self.seconds)))
            except RuntimeError:
                pass

    def _still_valid(self):
        """None while the countdown goes on, else the result it ends with."""
        return None

    def _countdown(self):
        mon = xbmc.Monitor()
        left, last = float(self.seconds), time.monotonic()
        while not self._done.is_set() and not mon.abortRequested():
            if self.session != self.player._session or self.player._switch_lock.locked():
                return self._finish('stay')
            over = self._still_valid()
            if over:
                return self._finish(over)
            now = time.monotonic()
            if not xbmc.getCondVisibility('Player.Paused'):   # like Plex: pausing holds the countdown
                left -= now - last
            last = now
            if left <= 0:
                return self._finish(self._run_out())
            self._show(left)
            mon.waitForAbort(0.1)
        self._finish('stay')

    def _run_out(self):
        return self.START if self.auto else 'stay'

    def _finish(self, result):
        with self._finish_lock:
            if self._done.is_set():
                return
            if self.session != self.player._session or self.player._switch_lock.locked():
                result = 'stay'
            self._done.set()
            self.result = result
        self.close()

    def onAction(self, action):
        if action.getId() in (xbmcgui.ACTION_NAV_BACK, xbmcgui.ACTION_PREVIOUS_MENU):
            self._finish('stay')
        elif action.getId() == ACTION_STOP:     # remote Stop: the same gentle stop as in fullscreen
            self._finish('stay')
            xbmc.executebuiltin('NotifyAll(plexux,stop)')


class UpNextCard(Card):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.episode = kwargs.get('episode')
        self.auto = options.number('up_next', options.AUTO) == options.AUTO

    def onInit(self):
        ep, show = self.episode, self.player.show or {}
        art = show.get('art') or {}
        self.setProperty('heading', S.get(S.UP_NEXT))
        self.setProperty('title', ep.get('title', ''))
        self.setProperty('sub', f"{show.get('title', '')}  ·  S{ep['season']} E{ep['episode']}".strip(' ·'))
        self.setProperty('poster', ops.local_art(ops.plain_url(art.get('poster'))))
        self.setProperty('play', S.get(S.NEXT_EPISODE))
        self.setProperty('skip', S.get(S.SKIP_CREDITS))
        self._begin()

    def _still_valid(self):
        if not self.player.isPlayingVideo() and self.player.end_reason:
            # the episode ended during the countdown: go on (a Stop from elsewhere keeps it stopped)
            return 'play' if self.player.end_reason == 'ended' else 'stop'

    def onClick(self, control_id):
        self._finish('play' if control_id == 10 else 'skip')


def text_width(text):
    """Roughly how wide a short text is in font_mini: Kodi only tells a skin, and only for buttons."""
    return round(sum(7.2 if c in "iljtfrI .,'" else 21 if c in 'mwMW' else 14.8 for c in text))


def let_go(card):
    """Free the window of a card a little later. With one of Kodi's own lists open above it (picture settings) Kodi works
    off its messages from inside that list, the last one for this window after it was gone: Kodi crashed (2026-12-27)."""
    timer = threading.Timer(LET_GO, lambda window: None, args=(card,))
    timer.daemon = True
    timer.start()


class SkipCard(Card):
    """One button for an intro, commercials or credits nothing follows; the marker's end closes it."""
    START = 'skip'
    LABELS = {INTRO: S.SKIP_INTRO, COMMERCIAL: S.SKIP_COMMERCIAL, CREDITS: S.SKIP_CREDITS}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.marker = kwargs['marker']

    def onInit(self):
        text = S.get(self.LABELS[self.marker.kind])
        self.setProperty('play', text)
        width = 104 + text_width(text)
        for control_id, inset in ((30, 0), (31, 0), (10, 0), (32, 96), (20, 56)):
            self.getControl(control_id).setWidth(width - inset)
        self.getControl(30).setPosition(1840 - width, 944)      # its right edge stays where it is
        self._begin()

    def _still_valid(self):
        try:
            position = self.player.getTime() if self.player.isPlayingVideo() else -1
        except RuntimeError:
            position = -1
        covered = HOME.getProperty('plexux_tracks_open')      # the episode list or a track list lies over it
        return None if self.marker.start <= position < self.marker.end - 1 and not covered else 'stay'

    def onClick(self, control_id):
        if control_id == 10:
            self._finish('skip')

    def onAction(self, action):
        # the video goes on underneath: its keys keep working while the button is up
        aid = action.getId()
        if aid in (ACTION_LEFT, ACTION_RIGHT):
            xbmc.executebuiltin('Seek(-10)' if aid == ACTION_LEFT else 'Seek(10)')
        elif aid in (ACTION_UP, ACTION_DOWN):
            self._finish('stay')
            xbmc.executebuiltin('ActivateWindow(videoosd)')
        else:
            super().onAction(action)
