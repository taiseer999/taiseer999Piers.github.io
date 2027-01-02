# -*- coding: utf-8 -*-
"""MasterWork: Inline Spotlight Search & Side-Menu Scope Switcher."""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import re
import sys
import urllib.parse

import xbmc
from arabic import AR, ar
import xbmcgui
import xbmcvfs

HOME = xbmcgui.Window(10000)
NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
SCOPES = ("movies", "tvshows", "everything")


def t(en, nl):
    return nl if NL else ar(en)


def _log(text):
    xbmc.log(f"[skin.master.work] search: {text}", xbmc.LOGINFO)


def _skin_get(key):
    return xbmc.getInfoLabel(f"Skin.String({key})") or ""


def _skin_set(key, val):
    val = (val or "").replace('"', "'")
    if val:
        xbmc.executebuiltin(f'Skin.SetString({key},"{val}")', True)
    else:
        xbmc.executebuiltin(f"Skin.Reset({key})", True)


def _scope():
    sc = _skin_get("masterwork.search.scope")
    return sc if sc in SCOPES else "movies"


def _scope_label(sc=None):
    sc = sc or _scope()
    if sc == "tvshows":
        return t("TV Shows", "TV Shows")
    if sc == "everything":
        return t("Everything", "Alles")
    return t("Movies", "Films")


def _load_history():
    out = []
    legacy = _skin_get("masterwork.search.history")
    if legacy:
        for tok in re.findall(r"['\"]([^'\"]+)['\"]", legacy):
            clean = tok.strip()
            if clean and clean.lower() not in {x.lower() for x in out}:
                out.append(clean)
        _skin_set("masterwork.search.history", "")
    for idx in range(1, 6):
        val = _skin_get(f"masterwork.search.hist{idx}").strip()
        if val and val.lower() not in {x.lower() for x in out}:
            out.append(val)
    if legacy and out:
        _save_history(out)
    return out[:5]


def _save_history(history):
    seen, out = set(), []
    for item in history:
        clean = (item or "").strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean)
    for idx in range(5):
        _skin_set(f"masterwork.search.hist{idx + 1}", out[idx] if idx < len(out) else "")


def _blur_fanart(fanart_url):
    if not fanart_url:
        return ""
    try:
        import blurbg
        blurbg.update(fanart_url)
        blurred = HOME.getProperty("masterwork.blurbg.blur")
        if blurred:
            return blurred
    except Exception as err:  # noqa: BLE001
        _log(f"blurbg: {err}")
    return fanart_url


def sync_home():
    """Sync history, scope label, and optional fanart background."""
    history = _load_history()
    HOME.setProperty("masterwork.search.hasrecent", "1" if history else "")
    HOME.setProperty("masterwork.search.scopelabel", _scope_label())
    bg_mode = _skin_get("masterwork.search.bg")
    last_fa = _skin_get("masterwork.search.lastfanart")
    if bg_mode == "raw" and last_fa:
        HOME.setProperty("masterwork.search.blurbg", last_fa)
    elif bg_mode == "fanart" and last_fa:
        HOME.setProperty("masterwork.search.blurbg", _blur_fanart(last_fa))
    else:
        HOME.setProperty("masterwork.search.blurbg", "")


def _rpc(method, params):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(req))).get("result") or {}
    except Exception as err:  # noqa: BLE001
        _log(f"{method}: {err}")
        return {}


def _find_fanart_and_counts(query):
    movies = _rpc("VideoLibrary.GetMovies", {
        "filter": {"operator": "contains", "field": "title", "value": query},
        "properties": ["title", "art"],
        "limits": {"start": 0, "end": 25},
    }).get("movies") or []

    shows = _rpc("VideoLibrary.GetTVShows", {
        "filter": {"operator": "contains", "field": "title", "value": query},
        "properties": ["title", "art"],
        "limits": {"start": 0, "end": 25},
    }).get("tvshows") or []

    fanart = ""
    for item in movies + shows:
        art = item.get("art") or {}
        fanart = art.get("fanart") or art.get("landscape") or ""
        if fanart:
            break
    return fanart, len(movies), len(shows)


def _xsp_search_url(media_type, query):
    payload = {
        "type": media_type,
        "rules": {"and": [{"field": "title", "operator": "contains", "value": [query]}]},
        "order": {"direction": "ascending", "method": "title"},
    }
    encoded = urllib.parse.quote(json.dumps(payload, separators=(",", ":")))
    return f"videodb://{media_type}/titles/?xsp={encoded}"


def run_query(query):
    query = (query or "").strip()
    if not query:
        return
    history = _load_history()
    _save_history([query] + [h for h in history if h.lower() != query.lower()])
    fanart, m_cnt, s_cnt = _find_fanart_and_counts(query)
    if fanart:
        _skin_set("masterwork.search.lastfanart", fanart)
    HOME.setProperty("masterwork.search.query", query)
    sync_home()

    sc = _scope()
    if sc == "tvshows":
        target = _xsp_search_url("tvshows", query)
    elif sc == "everything":
        target = _xsp_search_url("tvshows", query) if (s_cnt > 0 and m_cnt == 0) else _xsp_search_url("movies", query)
    else:
        if m_cnt == 0 and s_cnt > 0:
            _skin_set("masterwork.search.scope", "tvshows")
            HOME.setProperty("masterwork.search.scopelabel", _scope_label("tvshows"))
            target = _xsp_search_url("tvshows", query)
        else:
            target = _xsp_search_url("movies", query)

    if xbmc.getCondVisibility("Window.IsActive(videos)"):
        xbmc.executebuiltin(f"Container.Update({target})")
    else:
        xbmc.executebuiltin(f"ActivateWindow(Videos,{target},return)")


# ----------------------------------------------------------------------------- 0.79.0: the search of Arctic Fuse 3
# script.skinvariables has the search of Arctic Fuse 3 (results while you type, several sources, filters); the window is
# MasterWork's own (xml/script-skinvariables-multisearch.xml). Without that add-on the library search below is used.
ENGINE = "special://home/addons/script.skinvariables/resources/lib/multisearch/controller.py"
AF3 = "skin.arctic.fuse.3"
AF3_SOURCES = f"special://profile/addon_data/script.skinvariables/nodes/{AF3}/skinvariables-shortcut-searchwidgets.json"
AF3_PATHS = f"special://home/addons/{AF3}/shortcuts/skinvariables-multisearch-paths.json"
AF3_SETTINGS = f"special://profile/addon_data/{AF3}/settings.xml"
LAST = "SkinVariables.MultiSearch.searchwidgets.Query"


def af3_search():
    return xbmc.getCondVisibility("System.HasAddon(script.skinvariables)") and xbmcvfs.exists(ENGINE)


def _af3_params():
    """The sources you chose for the search in Arctic Fuse 3, when it is installed; else MasterWork's own four."""
    out = ""
    if xbmcvfs.exists(AF3_SOURCES) and xbmcvfs.exists(AF3_PATHS):
        out = f",skin={AF3},paths={AF3_PATHS}"
    try:
        with open(xbmcvfs.translatePath(AF3_SETTINGS), encoding="utf-8") as fh:
            if re.search(r'id="HomeSwitcher\.Search\.DisableDiscover"[^>]*>\s*true', fh.read(), re.I):
                out += ",no_discover"
    except OSError:
        pass
    return out


def open_af3(query=None):
    """Open the search; with a query it starts with that text (the window reads its last text from Home)."""
    if query is not None:
        HOME.setProperty(LAST, query)
    xbmc.executebuiltin("RunScript(script.skinvariables,run_multisearch,mediatype_lists,no_all_list,progress_dialog"
                        + _af3_params() + ")")


def remember_last():
    """Put the last text of the search window in the recent searches on Home."""
    query = HOME.getProperty(LAST).strip()
    history = _load_history()
    if len(query) > 1 and query != HOME.getProperty("masterwork.search.query") and (not history or history[0].lower() != query.lower()):
        HOME.setProperty("masterwork.search.query", query)
        _save_history([query] + [h for h in history if h.lower() != query.lower()])
        return True
    return False


def open_input():
    sync_home()
    if af3_search():
        open_af3()
        return
    typed = xbmcgui.Dialog().input(t("Search library", "Zoek in bibliotheek"), "")
    if typed and typed.strip():
        run_query(typed.strip())


def cycle_scope():
    cur = _scope()
    nxt = SCOPES[(SCOPES.index(cur) + 1) % len(SCOPES)]
    _skin_set("masterwork.search.scope", "" if nxt == "movies" else nxt)
    HOME.setProperty("masterwork.search.scopelabel", _scope_label(nxt))
    q = HOME.getProperty("masterwork.search.query")
    if q and xbmc.getCondVisibility("Window.IsActive(videos)"):
        run_query(q)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "input"
    if cmd == "sync":
        remember_last()
        sync_home()
        xbmc.sleep(1500)                                    # the search window stores its text just after Home is back
        if remember_last():
            sync_home()
    elif cmd == "cycle":
        cycle_scope()
    elif cmd == "hist" and len(sys.argv) > 2:
        idx = int(sys.argv[2]) - 1
        hist = _load_history()
        if 0 <= idx < len(hist):
            open_af3(hist[idx]) if af3_search() else run_query(hist[idx])
    else:
        open_input()
