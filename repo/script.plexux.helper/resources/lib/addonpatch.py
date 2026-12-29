"""Self-healing fixes for other add-ons (upstream issues, see plex-ux-analyse/UPSTREAM.md).

An add-on update restores its original files, so everything here is checked at every service start:

1. Kodi 22 / Python 3.14 crash: PlexKodiConnect's plugins declare <reuselanguageinvoker>true</reuselanguageinvoker>;
   Kodi keeps their Python interpreter alive after each widget call and the later teardown segfaults inside
   libpython (five crashes on 2026-09-23, the last ones sent Kodi into safe mode). Without interpreter reuse
   every call gets a fresh interpreter (a little slower, but stable).
2. Code fixes (FIXES): each replaces an exact snippet of the original code. When upstream changes that code
   (e.g. merges our pull request) the snippet is gone and the fix is simply no longer applied.
"""
import os
import shutil

import xbmcvfs

ADDONS = ('plugin.video.plexkodiconnect', 'plugin.video.plexkodiconnect.movies',
          'plugin.video.plexkodiconnect.tvshows')
ON, OFF = '<reuselanguageinvoker>true</reuselanguageinvoker>', '<reuselanguageinvoker>false</reuselanguageinvoker>'

PKC = 'plugin.video.plexkodiconnect/resources/lib/'
# (name, file below special://home/addons, original snippet, fixed snippet[, marker of an equivalent older fix])
FIXES = (
    ('pkc-stream-info', PKC + 'transfer.py',
     # croneter/PlexKodiConnect#2248: Kodi 22 TypeError, and only the first audio/subtitle track reached Kodi
     """        # Kodi documentation up to date? CAREFUL as type= seems to be cType=
        # and values= seems to be dictionary=
        listitem.addStreamInfo(**stream)
""",
     """        # Kodi's JSON-RPC streamdetails hold a list of dicts per type (one per
        # audio/subtitle track), and Kodi 22 only accepts string values here
        values = stream['dictionary']
        for entry in values if isinstance(values, list) else [values]:
            if not isinstance(entry, dict):
                continue
            listitem.addStreamInfo(
                cType=stream['cType'],
                dictionary={str(k): str(v) for k, v in entry.items()
                            if v is not None})
"""),
    ('pkc-continue-watching-titles', PKC + 'entrypoint.py',
     # croneter/PlexKodiConnect#2249: the On Deck title settings also for Plex's continueWatching hub
     "    if plex_type == v.PLEX_TYPE_EPISODE and key and 'onDeck' in key:\n",
     "    if plex_type == v.PLEX_TYPE_EPISODE and key and ('onDeck' in key or 'continueWatching' in key):\n"),
    ('pkc-tvshows-translatepath', 'plugin.video.plexkodiconnect.tvshows/default.py',
     # croneter/plugin.video.plexkodiconnect.tvshows#11: Kodi 22 TypeError for bytes
     "xbmcvfs.translatePath(__temp_path__.encode('utf-8'))",
     'xbmcvfs.translatePath(__temp_path__)'),
    ('pkc-low-memory-sync', PKC + 'library_sync/full_sync.py',
     # local tuning: smaller full-sync queues (the box was killed for memory during syncs)
     'PLAYSTATE_BATCH_SIZE = 5000\n\n# Max. number of plex_ids held in memory for later processing\n'
     'BACKLOG_QUEUE_SIZE = 10000\n# Max number of xmls held in memory\nXML_QUEUE_SIZE = 500\n',
     'PLAYSTATE_BATCH_SIZE = 500\n\n# Max. number of plex_ids held in memory for later processing\n'
     'BACKLOG_QUEUE_SIZE = 1000\n# Max number of xmls held in memory\nXML_QUEUE_SIZE = 50\n'),
    ('pkc-plexux-markers', PKC + 'skip_plex_markers.py',
     # local: PlexUX offers intros, commercials and credits itself (player.py). It says so for every video whose
     # markers it has loaded, whatever comes after it; with the helper stopped PKC behaves as before.
     """    within_marker = None
    marker_definition = None
""",
     """    if xbmc.getInfoLabel('Window(Home).Property(plexux_markers)'):
        if app.APP.skip_markers_dialog is not None:
            app.APP.skip_markers_dialog.close()
            app.APP.skip_markers_dialog = None
        return
    within_marker = None
    marker_definition = None
"""),
    # Script SkinVariables builds the menus and home rows of the skin. Each question to Kodi waits for the next drawn
    # frame (~40 ms at 24 Hz), and 2742 of the 2755 it asked were whether "True" is true: 74 s, of it 4 s of work.
    ('skinvariables-true', 'script.skinvariables/resources/lib/operations.py',
     """    if not condition:
        return True  # No condition set so we treat as True
""",
     """    if not condition or condition in ('True', 'true'):
        return True  # No condition set so we treat as True
"""),
    # the same 30 files were read and parsed 828 times
    ('skinvariables-datafiles', 'script.skinvariables/resources/lib/shortcuts/template/part.py',
     """            file = load_filecontent(f'{SKIN_BASEDIR}/{SHORTCUTS_FOLDER}/{datafile}')
            func = xml_to_json if datafile.endswith('.xml') else loads
            meta = func(file) if file else {}
""",
     """            if datafile not in _DATAFILES:
                file = load_filecontent(f'{SKIN_BASEDIR}/{SHORTCUTS_FOLDER}/{datafile}')
                func = xml_to_json if datafile.endswith('.xml') else loads
                _DATAFILES[datafile] = dumps(func(file) if file else {})
            meta = loads(_DATAFILES[datafile])
"""),
    ('skinvariables-datafiles-cache', 'script.skinvariables/resources/lib/shortcuts/template/part.py',
     """from json import loads
""",
     """from json import dumps, loads
"""),
    ('skinvariables-datafiles-dict', 'script.skinvariables/resources/lib/shortcuts/template/part.py',
     """

class TemplatePart():
""",
     """
_DATAFILES = {}     # parsed once per build


class TemplatePart():
"""),
    # the bar had four steps and nearly all the work was in one of them
    ('skinvariables-progress', 'script.skinvariables/resources/lib/shortcuts/template/document.py',
     """        content += [
            text
            for definition in self.meta['genxml']
            for text in TemplatePart(self.template, definition, **params).get_content()
        ]
""",
     """        for definition in self.meta['genxml']:
            content += TemplatePart(self.template, definition, **params).get_content()
            self.template.p_dialog.update(message=f'{get_localized(32047)}...')
"""),
    ('skinvariables-progress-total', 'script.skinvariables/resources/lib/shortcuts/template/controller.py',
     """                total=4,
""",
     """                total=4 + len(self.meta.get('genxml', [])),
"""),
    ('pkc-plexux-rate-clip', PKC + 'kodimonitor.py',
     # local: PlexUX Helper plays a black clip to switch the TV's refresh rate ahead of a video
     # (player.switch_ahead). PKC set up a playqueue for it and read Kodi's database right when the clip was
     # stopped again; Kodi's own database write for that stop then waited on PKC, PKC on Kodi's main thread,
     # which waited for the write: Kodi froze (2026-10-21 22:51). The clip is none of PKC's business.
     """            LOG.debug("Method: %s Data: %s", method, data)

        if method == "Player.OnPlay":
""",
     """            LOG.debug("Method: %s Data: %s", method, data)
        if method.startswith(('Player.', 'Playlist.')) and 'plexux_rate_' in str(data):
            return

        if method == "Player.OnPlay":
"""),
    ('pkc-plexux-reload-skin', PKC + 'kodimonitor.py',
     # local: after a stop between 60 s and 3 min (Kodi ignores such resume points, PKC keeps them) PKC reloads
     # the skin. That destroyed a PlexUX page waiting behind the video under its feet and Kodi crashed in its next
     # call (2026-10-16, twice 2026-10-21). The helper reloads once its pages are gone (actions.page_open).
     """    if reload_skin:
        xbmc.executebuiltin('ReloadSkin()')
""",
     """    if reload_skin and xbmc.getInfoLabel('Window(Home).Property(plexux_pages)'):
        xbmc.executebuiltin('SetProperty(plexux_reload_skin,1,home)')
        xbmc.executebuiltin('Container.Refresh')
    elif reload_skin:
        xbmc.executebuiltin('ReloadSkin()')
"""),
    ('pkc-plexux-version', PKC + 'plex_api/media.py',
     # local: PlexUX asks on its own page which file of a title plays (versions.py). Started elsewhere PKC asks itself.
     """        for entry in self.xml.iterfind('./Media'):
            count += 1
""",
     """        for entry in self.xml.iterfind('./Media'):
            count += 1
        import xbmcgui
        chosen = xbmcgui.Window(10000).getProperty('plexux_version').split(':')
        if len(chosen) == 2 and chosen[0] == str(self.plex_id) and int(chosen[1]) < count:
            self.mediastream = int(chosen[1])
            return self.mediastream
"""),
    ('pkc-plexux-short-play', PKC + 'kodimonitor.py',
     # local: a title stopped within its first minute is none of PKC's business, but it wrote NULL as playcount and
     # date: a watched episode started by mistake lost its tick in Kodi until the next sync (2026-12-27).
     """        # Annoying Plex bug - it'll reset an already watched video to unwatched
        playcount = None
        last_played = None
""",
     """        # PlexUX: keep the tick and the date of a title that was only looked into
        with kodi_db.KodiVideoDB(lock=False) as kodidb:
            kodidb.cursor.execute('SELECT lastPlayed FROM files WHERE idFile = ?', (db_item['kodi_fileid'], ))
            last_played = (kodidb.cursor.fetchone() or (None, ))[0]
"""),
    ('skinvariables-multisearch-plexux', 'script.skinvariables/resources/lib/multisearch/results.py',
     # local: Arctic Fuse 3.5 replaced its search window by SkinVariables' multisearch (a script window, so the
     # keymap can't reach it). OK on a result ran ActivateWindow(Videos,<folder>) / PlayMedia(<file>) - a movie
     # started at once, without PlexUX's page and waiting screen. Library titles now open PlexUX's page.
     """    def get_builtin(self):
        if self.item.is_folder:
""",
     """    def get_builtin(self):
        # PlexUX: titles from the Kodi library open PlexUX's detail page (the focused item is the clicked one)
        import xbmc
        if (xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.plexkodiconnect)')
                and xbmc.getInfoLabel('ListItem.DBTYPE') in ('movie', 'tvshow', 'season', 'episode')
                and xbmc.getInfoLabel('ListItem.DBID').isdigit()
                and xbmc.getCondVisibility('System.AddonIsEnabled(script.plexux.helper)')):
            return 'NotifyAll(plexux,search_select)'
        if self.item.is_folder:
"""),
    ('tmdbhelper-stop-race', 'plugin.video.themoviedb.helper/resources/tmdbhelper/lib/monitor/player.py',
     # jurialmunkey/plugin.video.themoviedb.helper#1910: callbacks after playback stopped raise RuntimeError
     """    def get_playingitem(self):
        # Check that video other than dummy splash video is playing
        if self.getPlayingFile() and self.getPlayingFile().endswith('dummy.mp4'):
""",
     """    def get_playingitem(self):
        # Callbacks can still arrive after playback has stopped. Kodi then raises
        # RuntimeError from getPlayingFile(), getTotalTime(), getVideoInfoTag() etc.
        try:
            self._get_playingitem()
        except RuntimeError:
            self.reset_properties()

    def _get_playingitem(self):
        # Check that video other than dummy splash video is playing
        playing_file = self.getPlayingFile()
        if playing_file and playing_file.endswith('dummy.mp4'):
"""),
    ('tmdbhelper-stop-race-sync', 'plugin.video.themoviedb.helper/resources/tmdbhelper/lib/monitor/player.py',
     """            if (self.getTime() / self.getTotalTime()) < 0.8:
                return
        except ZeroDivisionError:""",
     """            if (self.getTime() / self.getTotalTime()) < 0.8:
                return
        except (ZeroDivisionError, RuntimeError):"""),
)


def _write(path, text):
    backup = path + '.bak.plexux'
    if not os.path.exists(backup):
        shutil.copyfile(path, backup)
    tmp = path + '.plexux.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    os.replace(tmp, path)


def _patch_invoker_reuse(changed, current):
    for addon_id in ADDONS:
        path = xbmcvfs.translatePath(f'special://home/addons/{addon_id}/addon.xml')
        try:
            with open(path, encoding='utf-8') as f:
                text = f.read()
        except OSError:
            continue
        if ON not in text:
            current.append(addon_id)
            continue
        _write(path, text.replace(ON, OFF))
        changed.append(addon_id)


# PlexUX 0.6 changed the same places in its own way: put them back before the fixes above are applied
# (file, what 0.6 wrote, original)
RETIRED = [
    (PKC + 'skip_plex_markers.py',
     """def _plexux_upnext(start):
    # PlexUX Helper shows its own Up Next card for these credits (Window(Home).Property(plexux_upnext_at))
    value = xbmc.getInfoLabel('Window(Home).Property(plexux_upnext_at)')
    try:
        return bool(value) and start >= float(value) - 1
    except ValueError:
        return False


""", ''),
    (PKC + 'skip_plex_markers.py',
     "        if typus == 'credits' and (_should_skip_credits_popup() or _plexux_upnext(start)):\n",
     "        if typus == 'credits' and _should_skip_credits_popup():\n"),
    (PKC + 'skip_plex_markers.py',
     """        # PlexUX owns intro markers only after it has successfully loaded them for this video.
        # With the helper stopped or without markers PKC keeps its original behaviour.
        if typus == 'intro' and xbmc.getInfoLabel('Window(Home).Property(plexux_intro_markers)'):
            continue
""", ''),
]


def _remove_retired(changed):
    for relative, old, new in RETIRED:
        path = xbmcvfs.translatePath('special://home/addons/' + relative)
        try:
            with open(path, encoding='utf-8', newline='') as f:
                text = f.read()
        except OSError:
            continue
        nl = '\r\n' if '\r\n' in text else '\n'
        old, new = old.replace('\n', nl), new.replace('\n', nl)
        if old in text:
            _write(path, text.replace(old, new))
            changed.append(f'retired: {relative}')


def _apply_fixes(changed, current, skipped):
    for name, relative, old, new, *marker in FIXES:
        path = xbmcvfs.translatePath('special://home/addons/' + relative)
        if name.startswith('tmdbhelper-') and os.path.isdir(xbmcvfs.translatePath('special://home/addons/plugin.program.abukarimtools')):
            continue                                  # AB Tools guards the same function itself
        try:
            with open(path, encoding='utf-8', newline='') as f:
                text = f.read()
        except OSError:
            continue                                  # add-on not installed
        nl = '\r\n' if '\r\n' in text else '\n'
        old, new = old.replace('\n', nl), new.replace('\n', nl)
        if new in text or (marker and marker[0] in text):
            current.append(name)
        elif text.count(old) == 1:
            _write(path, text.replace(old, new))
            changed.append(name)
        else:                                         # upstream changed the code: nothing to fix any more
            skipped.append(name)


def ensure_patched():
    changed, current, skipped = [], [], []
    _patch_invoker_reuse(changed, current)
    _remove_retired(changed)
    _apply_fixes(changed, current, skipped)
    return {'changed': changed, 'current': current, 'skipped': skipped}
