"""What comes next, while an episode runs: a row with this episode and the ones after it (Down on the controls)."""
import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import store, widgets
from resources.lib import strings as S
from resources.lib.actions import log

HOME = xbmcgui.Window(10000)
LIMIT = 60
ACTION_UP = 3


def rows(following):
    """Library entries of the current episode and what follows it, in story order."""
    ids = [e['episodeid'] for e in following[:LIMIT]]
    with store.connect() as db:
        found = {i['id']: i for i in store.add_art(db, store.episodes(
            db, f'WHERE v.idEpisode IN ({",".join("?" * len(ids))})', tuple(ids), limit=len(ids)))}
    return [found[i] for i in ids if i in found]


def left_text(following, short=False):
    """'Noch 5 Folgen' of this season (and of the show when it has more seasons; short: without that)."""
    season = following[0]['season']
    here, total = sum(e['season'] == season for e in following) - 1, len(following) - 1
    if not total:
        return S.get(S.LAST_EPISODE)
    text = S.get(S.LEFT_IN_SEASON, here, S.season_label(season)) if here else S.get(S.LAST_OF_SEASON)
    return f'{text}  ·  {S.get(S.LEFT_IN_SHOW, total)}' if total > here and not short else text


class Upcoming(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.following, self.items = kwargs['following'], kwargs['items']
        self.chosen, self.controls = None, False

    def onInit(self):
        self.setProperty('heading', S.get(S.UP_NEXT))
        self.setProperty('left', left_text(self.following))
        lis = []
        for n, item in enumerate(self.items):
            li = xbmcgui.ListItem(item['title'], offscreen=True)
            li.setArt({'thumb': item['art'].get('thumb', '')})
            meta = [S.get(S.PLAYING_NOW) if not n else f"S{item['season']} E{item['episode']}",
                    item['runtime'] and widgets.minutes(item['runtime'])]
            li.setProperties({'meta': widgets.SEP.join(m for m in meta if m), 'now': '' if n else '1',
                              'watched': '1' if item['playcount'] and n else ''})
            position, total = item['resume']
            if position and total and n:
                li.setProperty('percent', str(int(100 * position / total)))
                li.getVideoInfoTag().setResumePoint(position, total)
            lis.append(li)
        control = self.getControl(50)
        control.addItems(lis)
        control.selectItem(min(1, len(lis) - 1))
        self.setFocusId(50)

    def onAction(self, action):
        if action.getId() == ACTION_UP:          # back up to the controls it was opened from
            self.controls = True
            self.close()
        else:
            super().onAction(action)

    def onClick(self, control_id):
        if control_id == 50:
            position = self.getControl(50).getSelectedPosition()
            if 0 < position < len(self.items):
                wanted = self.items[position]['id']
                self.chosen = next(e for e in self.following if e['episodeid'] == wanted)
            self.close()


def show(playback):
    following = list(playback.following)
    if not following or not playback.isPlayingVideo():
        return
    items = rows(following)
    if not items or items[0]['id'] != following[0]['episodeid']:
        return
    HOME.setProperty('plexux_tracks_open', '1')      # no skip button or Up Next card over it (player.tick)
    HOME.setProperty('plexux_upcoming', '1')         # the time bar makes room (DialogSeekBar.xml)
    try:
        window = Upcoming('script-plexux-upcoming.xml', xbmcaddon.Addon().getAddonInfo('path'), 'default', '1080i',
                          following=following, items=items)
        window.doModal()
        chosen, controls = window.chosen, window.controls
        del window
    finally:
        HOME.clearProperty('plexux_tracks_open')
        HOME.clearProperty('plexux_upcoming')
    if chosen:
        log(f"upcoming: episode {chosen['episodeid']} chosen")
        playback.play_episode(chosen)
    elif controls:
        xbmc.executebuiltin('ActivateWindow(videoosd)')
