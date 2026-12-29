import json
import sys
import threading
import time

import xbmc
import xbmcgui

from resources.lib import actions
from resources.lib import addonpatch
from resources.lib import boxsettings
from resources.lib import install
from resources.lib import options
from resources.lib import player
from resources.lib import refresh
from resources.lib import seek
from resources.lib import setup
from resources.lib import texts


# All add-ons in Kodi share one Python lock. A thread that comes back from a call into Kodi waits for it this long while
# another one computes (default 5 ms): a page makes a hundred such calls while PlexKodiConnect or TMDb Helper work.
sys.setswitchinterval(0.0005)

SEEK = seek.SeekController()   # Plex-like sum of the jumps (+10 s, +20 s ...), display only
PLAYBACK = None             # player.Playback, created once the service runs
ROWS = refresh.Refresher()   # home rows and search index follow the library
INSTALLATION = install.Installation(ROWS.fill)   # what a new installation still needs; the key mapping
HOME = xbmcgui.Window(10000)


class Service(xbmc.Monitor):
    def onSettingsChanged(self):
        options.apply_to_skin()
        texts.apply()

    def onNotification(self, sender, method, data):
        if method == 'Player.OnSeek':
            SEEK.observe(data)
            return
        if method == 'Player.OnPause':
            player.on_pause()
            return
        if method == 'Player.OnStop':
            ROWS.ask('continue', 4, force=True)     # Plex has the new position by then
            return
        if method in ('VideoLibrary.OnUpdate', 'VideoLibrary.OnRemove', 'VideoLibrary.OnScanFinished',
                      'VideoLibrary.OnCleanFinished'):
            ROWS.library_changed()
            return
        if sender != 'plexux':
            return
        if method == 'Other.continue_changed':
            ROWS.ask('continue', force=True)
            return
        if method.startswith('Other.search') and method != 'Other.search_select':
            from resources.lib import search
            threading.Thread(target=self._run, args=(lambda: search.on_message(method[6:]), ''), daemon=True).start()
            return
        if method in ('Other.next_episode', 'Other.prev_episode'):
            if PLAYBACK:
                PLAYBACK.play_neighbour(method[6:10])
            return
        if method == 'Other.busy_back':
            # while PlexKodiConnect prepares a start, Kodi's busy window (invisible then) lies over our waiting screen
            if HOME.getProperty('plexux_waiting'):
                HOME.setProperty('plexux_call_off', '1')
            else:
                xbmc.executebuiltin('Action(Back)')
            return
        if method in ('Other.stop', 'Other.back'):
            from resources.lib import details
            if method == 'Other.back' and xbmc.getCondVisibility('Player.Forwarding | Player.Rewinding'):     # Back ends the skipping first (Lucent)
                xbmc.executebuiltin('PlayerControl(Play)')
            elif not details.request_stop():
                xbmc.executebuiltin('PlayerControl(Stop)')
            return
        if method in ('Other.tracks_audio', 'Other.tracks_subtitle'):
            from resources.lib import tracks
            threading.Thread(target=self._run, args=(lambda: tracks.pick(method[13:]), ''), daemon=True).start()
            return
        if method == 'Other.upcoming':
            if PLAYBACK:
                from resources.lib import upcoming
                threading.Thread(target=self._run, args=(lambda: upcoming.show(PLAYBACK), ''), daemon=True).start()
            return
        if method == 'Other.open':                  # OK on a title of a row: [type, Kodi id, the hub's background]
            kind, dbid, art = (*json.loads(data), '')[:3]
            threading.Thread(target=self._run, args=(lambda: actions.open_details(kind, int(dbid), art), ''), daemon=True).start()
            return
        if method == 'Other.open_details':
            # transition tests (plex-ux-analyse/tools/trans_cap.py): a page opened by the service like from a hub
            item = json.loads(data or '{}')
            threading.Thread(target=self._run, args=(lambda: actions.open_details(item['dbtype'], int(item['dbid'])), ''),
                             daemon=True).start()
            return
        if method.startswith('Other.lib_'):
            # Plex tabs on the hubs (Library / Collections / Categories) and the library pages
            from resources.lib import library
            threading.Thread(target=self._run, args=(lambda: library.on_message(method[6:]), ''),
                             daemon=True).start()
            return
        handler = {'Other.select': (actions.on_select, 'Action(Select)'),
                   'Other.search_select': (actions.on_search_select, ''),
                   'Other.menu': (actions.on_menu, 'Action(ContextMenu)')}.get(method)
        if handler:
            # Run off the monitor thread: windows opened here block until closed
            threading.Thread(target=self._run, args=handler, daemon=True).start()

    @staticmethod
    def _run(func, fallback):
        try:
            func()
        except Exception as exc:  # never leave OK dead: fall back to Kodi's own action
            actions.log(f'{getattr(func, "__name__", func)} failed: {exc!r}', xbmc.LOGERROR)
            if fallback:
                xbmc.executebuiltin(fallback)


if __name__ == '__main__':
    reload_pending = False
    next_reload_check = next_idle_check = 0.0
    tv_off_sent = False
    HOME.clearProperty(actions.PAGES)   # pages of a service that was stopped can't hold reloads back
    HOME.clearProperty('plexux_waiting')   # nor keep Kodi's busy spinner hidden
    try:
        fixes = addonpatch.ensure_patched()
        actions.log(f'fixes for other add-ons: {fixes}')
        if fixes['changed']:
            xbmc.executebuiltin('UpdateLocalAddons')   # re-read the changed addon.xml files
        try:
            settings = boxsettings.ensure()
        except Exception as exc:   # e.g. a future Kodi renamed a setting: never block the skin patches
            settings = {'changed': [], 'reload_skin': False}
            actions.log(f'box settings check failed: {exc!r}', xbmc.LOGERROR)
        actions.log(f'box settings checked: {settings}')
        reload_pending = settings['reload_skin']
        if xbmc.getSkinDir() == setup.SKIN and (setup.ensure_menu() or not setup.generated_file()):
            setup.rebuild()          # reloads the skin itself when the files are ready
    except Exception as exc:
        # The UI must remain usable even if a read-only profile or a future Kodi
        # change prevents maintenance of one of the companion files.
        actions.log(f'persistent asset check failed: {exc!r}', xbmc.LOGERROR)
    texts.apply()                       # Kodi's language may have changed
    from resources.lib import library
    from resources.lib import details
    from resources.lib import ratings

    def with_plex():
        """What needs a Plex server starts when PlexKConnect is there, also when it is installed later."""
        wait = xbmc.Monitor()
        while not install.has(install.PKC):
            if wait.waitForAbort(15):
                return
        ROWS.start()
        threading.Thread(target=library.publish_tabs_when_ready, daemon=True).start()
        ratings.sync_forever()
    threading.Thread(target=with_plex, daemon=True).start()
    from resources.lib import keywatch
    threading.Thread(target=keywatch.watch_forever, daemon=True).start()
    player.publish_strings()
    PLAYBACK = player.Playback()
    actions.log('service started')
    monitor = Service()
    # info labels take Kodi's GUI lock: 4 Hz is quick enough for the hub date, the Up Next card and the OSD timeout
    while not monitor.waitForAbort(0.25):
        SEEK.tick()
        try:
            PLAYBACK.tick()
            if PLAYBACK.isPlayingVideo():     # the controls exist only over a video; the check waits for a frame
                player.osd_tick()
        except Exception as exc:
            actions.log(f'playback tick: {exc!r}', xbmc.LOGWARNING)
        try:
            details.colors_prefetch_tick()
        except Exception as exc:
            actions.log(f'colour prefetch: {exc!r}', xbmc.LOGWARNING)
        try:
            INSTALLATION.tick()
        except Exception as exc:          # e.g. PlexKodiConnect is just writing its database: again in 3 s
            actions.log(f'installation: {exc!r}', xbmc.LOGWARNING)
        if time.monotonic() >= next_idle_check:
            next_idle_check = time.monotonic() + 30
            idle = xbmc.getGlobalIdleTime()
            if idle < 60:
                tv_off_sent = False
            elif 0 < options.number('tv_off', 0) * 60 <= idle and not tv_off_sent and not xbmc.getCondVisibility('Player.Playing'):
                tv_off_sent = True
                actions.log(f'no input for {idle // 60} min and nothing playing: TV standby')
                xbmc.executebuiltin('CECStandby')
        if (reload_pending or HOME.getProperty(actions.RELOAD_SKIN)) and time.monotonic() >= next_reload_check:
            next_reload_check = time.monotonic() + 2.0
            # a reload under a PlexUX page (also one hidden behind the video) destroys its controls: Kodi crashed
            if (not xbmc.Player().isPlaying() and not xbmc.getCondVisibility('System.HasActiveModalDialog')
                    and not HOME.getProperty(actions.PAGES)):
                actions.log(f"skin reload{' (deferred from PKC)' if HOME.getProperty(actions.RELOAD_SKIN) else ''}")
                reload_pending = False
                HOME.clearProperty(actions.RELOAD_SKIN)
                xbmc.executebuiltin('ReloadSkin()')
    from resources.lib import search
    search.INDEX.close()
    SEEK.close()
    PLAYBACK.shutdown()
