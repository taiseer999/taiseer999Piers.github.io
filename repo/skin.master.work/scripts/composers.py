# -*- coding: utf-8 -*-
"""MasterWork 4.0.0: the Composer quick filter.

Scans library movies/tvshows for composers (via local NFO + TMDb fallback),
incrementally caches per-item composers per kind (instant <5ms on subsequent opens;
only scans newly added titles), stops cleanly if the user exits the view or Kodi
aborts, and opens a filtered smart playlist on selection.

    RunScript(special://skin/scripts/composers.py [movies|tvshows])
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import os
import re
import urllib.parse
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

import xbmc
import xbmcgui
import xbmcvfs

from arabic import ar

PROFILE = xbmcvfs.translatePath("special://profile/")
DATA_DIR = os.path.join(PROFILE, "addon_data", "skin.master.work")


def log(text):
    xbmc.log(f"[skin.master.work] composers: {text}", xbmc.LOGINFO)


def _item_cache_path(kind):
    return os.path.join(DATA_DIR, f"composers_items_{kind}_v2.json")


def _load_item_cache(kind):
    path = _item_cache_path(kind)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return data
        except Exception:
            log("Item cache read failed")
    return {}


def _save_item_cache(kind, items_map):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(_item_cache_path(kind), "w", encoding="utf-8") as fh:
            json.dump(items_map, fh)
    except Exception:
        log("Item cache write failed")


def _parse_nfo_composers(filepath):
    """Parse composer names from a single NFO file."""
    composers = []
    if not os.path.isfile(filepath):
        return composers
    try:
        tree = ET.parse(filepath)
        root = tree.getroot()
    except Exception:
        return composers

    def _add(name):
        name = (name or "").strip()
        if name and name not in composers:
            composers.append(name)

    def _extract_from_element(el):
        name_el = el.find("name")
        if name_el is None:
            return
        name = (name_el.text or "").strip()
        if not name:
            return
        role_el = el.find("role")
        if role_el is not None:
            role_text = (role_el.text or "").lower()
            role_subrole = (role_el.attrib.get("subrole", "") or "").lower()
            if "composer" in role_text or "composer" in role_subrole:
                _add(name)
        subrole_el = el.find("subrole")
        if subrole_el is not None and "composer" in (subrole_el.text or "").lower():
            _add(name)
        if "composer" in (el.get("subrole", "") or "").lower():
            _add(name)

    for el in root.iter("crew"):
        _extract_from_element(el)
    for el in root.iter("actor"):
        _extract_from_element(el)
    for comp in root.iter("composer"):
        _add(comp.text)

    return composers


def _get_tmdb_key():
    try:
        import info
        return info.tmdb_key()
    except Exception:  # noqa: BLE001
        return None


def _resolve_tmdb_id(uniqueid, title, is_tv):
    """Resolve TMDb ID from uniqueid (tmdb, imdb, tvdb) or title search."""
    tid = str((uniqueid.get("tmdb") or "")).strip()
    if tid.isdigit():
        return tid
    if not _get_tmdb_key():
        return ""
    try:
        import info
        imdb_id = str((uniqueid.get("imdb") or "")).strip()
        if imdb_id.startswith("tt"):
            res = info.tmdb(f"find/{imdb_id}", external_source="imdb_id") or {}
            hits = res.get("tv_results" if is_tv else "movie_results") or res.get("movie_results") or res.get("tv_results") or []
            if hits and hits[0].get("id"):
                return str(hits[0]["id"])
        tvdb_id = str((uniqueid.get("tvdb") or "")).strip()
        if is_tv and tvdb_id.isdigit():
            res = info.tmdb(f"find/{tvdb_id}", external_source="tvdb_id") or {}
            hits = res.get("tv_results") or []
            if hits and hits[0].get("id"):
                return str(hits[0]["id"])
        if title:
            res = info.tmdb("search/tv" if is_tv else "search/movie", query=title) or {}
            hits = res.get("results") or []
            if hits and hits[0].get("id"):
                return str(hits[0]["id"])
    except Exception:  # noqa: BLE001
        pass
    return ""


def _get_movie_credits(tmdb_id):
    try:
        import info
        time.sleep(0.06)
        credits = (info.tmdb(f"movie/{tmdb_id}/credits") or {}).get("crew") or []
        names = []
        for crew in credits:
            job = (crew.get("job") or "").lower()
            dept = (crew.get("department") or "").lower()
            if ("composer" in job or (dept == "sound" and job in ("music", "original music", "theme music"))) and crew.get("name"):
                if crew["name"] not in names:
                    names.append(crew["name"])
        return names
    except Exception:  # noqa: BLE001
        return []


def _extract_crew_composers(crew_list):
    names = []
    for crew in crew_list or []:
        dept = (crew.get("department") or "").lower()
        jobs = [crew.get("job") or ""] + [str(j.get("job") or "") for j in (crew.get("jobs") or []) if isinstance(j, dict)]
        is_comp = any(
            "composer" in j.lower()
            or (dept == "sound" and ("music" in j.lower() or "score" in j.lower()))
            for j in jobs
        )
        if is_comp and crew.get("name") and crew["name"] not in names:
            names.append(crew["name"])
    return names


def _clean_search_title(title):
    return re.sub(r"\s*\(\d{4}\)\s*$", "", (title or "").strip()).strip()


def _tvmaze_composer(title, imdb_id="", tvdb_id=""):
    base = "https://api.tvmaze.com"
    urls = []
    if imdb_id and imdb_id.startswith("tt"):
        urls.append(f"{base}/lookup/shows?imdb={urllib.parse.quote(imdb_id)}")
    if tvdb_id and str(tvdb_id).isdigit():
        urls.append(f"{base}/lookup/shows?thetvdb={urllib.parse.quote(str(tvdb_id))}")
    clean = _clean_search_title(title)
    if clean:
        urls.append(f"{base}/singlesearch/shows?q={urllib.parse.quote(clean)}&embed=crew")

    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Kodi-skin.master.work"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                show = json.loads(resp.read().decode("utf-8"))
            crew = ((show.get("_embedded") or {}).get("crew")) or []
            if not crew and show.get("id"):
                c_url = f"{base}/shows/{show['id']}/crew"
                c_req = urllib.request.Request(c_url, headers={"User-Agent": "Kodi-skin.master.work"})
                with urllib.request.urlopen(c_req, timeout=6) as c_resp:
                    crew = json.loads(c_resp.read().decode("utf-8")) or []
            names = []
            for entry in crew:
                ctype = (entry.get("type") or "").lower()
                person = ((entry.get("person") or {}).get("name") or "").strip()
                if ("composer" in ctype or "music" in ctype) and person and person not in names:
                    names.append(person)
            if names:
                return names
        except Exception:  # noqa: BLE001
            continue
    return []


def _anilist_composer(title):
    clean = _clean_search_title(title)
    if not clean:
        return []
    query = """
    query ($search: String) {
      Page(perPage: 3) {
        media(search: $search, type: ANIME, sort: POPULARITY_DESC) {
          staff(perPage: 15, sort: RELEVANCE) {
            edges {
              role
              node { name { full } }
            }
          }
        }
      }
    }"""
    try:
        payload = json.dumps({"query": query, "variables": {"search": clean}}).encode("utf-8")
        req = urllib.request.Request(
            "https://graphql.anilist.co",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "Kodi-skin.master.work"},
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        media_list = (((data.get("data") or {}).get("Page") or {}).get("media")) or []
        names = []
        for m in media_list:
            edges = ((m.get("staff") or {}).get("edges")) or []
            for edge in edges:
                role = (edge.get("role") or "").lower()
                full = (((edge.get("node") or {}).get("name") or {}).get("full") or "").strip()
                if ("music" in role or "composer" in role) and full and full not in names:
                    names.append(full)
            if names:
                return names
    except Exception:  # noqa: BLE001
        pass
    return []


def _get_tv_credits(tmdb_id, title="", imdb_id="", tvdb_id=""):
    try:
        import info
        if tmdb_id and str(tmdb_id).isdigit():
            for endpoint in (
                f"tv/{tmdb_id}/aggregate_credits",
                f"tv/{tmdb_id}/credits",
                f"tv/{tmdb_id}/season/1/credits",
                f"tv/{tmdb_id}/season/1/episode/1/credits",
            ):
                time.sleep(0.05)
                credits = (info.tmdb(endpoint) or {}).get("crew") or []
                names = _extract_crew_composers(credits)
                if names:
                    return names
    except Exception:  # noqa: BLE001
        pass
    names = _tvmaze_composer(title, imdb_id=imdb_id, tvdb_id=tvdb_id)
    if names:
        return names
    return _anilist_composer(title)


def _resolve_item_composers(it, is_tv):
    filepath = it.get("file", "")
    title = it.get("title", "")
    uniqueid = it.get("uniqueid") or {}

    nfo_path = os.path.splitext(filepath)[0] + ".nfo" if not filepath.endswith(("/", "\\")) else ""
    if not nfo_path or not os.path.isfile(nfo_path):
        dirn = filepath.rstrip("/\\") if is_tv else os.path.dirname(filepath)
        fallback = os.path.join(dirn, "tvshow.nfo" if is_tv else "movie.nfo")
        if os.path.isfile(fallback):
            nfo_path = fallback

    found = _parse_nfo_composers(nfo_path) if nfo_path else []

    if not found and is_tv and it.get("tvshowid"):
        try:
            ep_raw = xbmc.executeJSONRPC(json.dumps({
                "jsonrpc": "2.0", "id": 2,
                "method": "VideoLibrary.GetEpisodes",
                "params": {
                    "properties": ["file"],
                    "tvshowid": it["tvshowid"],
                    "limits": {"end": 1},
                },
            }))
            episodes = (json.loads(ep_raw).get("result") or {}).get("episodes") or []
            if episodes and episodes[0].get("file"):
                ep_nfo = os.path.splitext(episodes[0]["file"])[0] + ".nfo"
                if os.path.isfile(ep_nfo):
                    found = _parse_nfo_composers(ep_nfo)
        except Exception:  # noqa: BLE001
            pass

    if not found:
        resolved_tmdb = _resolve_tmdb_id(uniqueid, title, is_tv)
        if is_tv:
            found = _get_tv_credits(
                resolved_tmdb,
                title=title,
                imdb_id=str(uniqueid.get("imdb") or "").strip(),
                tvdb_id=str(uniqueid.get("tvdb") or "").strip(),
            )
        elif resolved_tmdb and resolved_tmdb.isdigit():
            found = _get_movie_credits(resolved_tmdb)

    return found


def run(force_refresh=False):
    kind = sys.argv[1] if len(sys.argv) > 1 else "movies"
    is_tv = kind == "tvshows"
    method = "VideoLibrary.GetTVShows" if is_tv else "VideoLibrary.GetMovies"
    key = "tvshows" if is_tv else "movies"
    monitor = xbmc.Monitor()

    try:
        raw = xbmc.executeJSONRPC(json.dumps({
            "jsonrpc": "2.0", "id": 1,
            "method": method,
            "params": {"properties": ["file", "title", "uniqueid"]},
        }))
        items = (json.loads(raw).get("result") or {}).get(key) or []

        item_cache = {} if force_refresh else _load_item_cache(kind)
        uncached = [it for it in items if it.get("file") and it["file"] not in item_cache]

        if uncached:
            log(f"Scanning {len(uncached)} uncached {key} items (cached: {len(items) - len(uncached)})")
            prog = xbmcgui.DialogProgressBG()
            aborted = False
            try:
                prog.create(ar("Composers"), ar(f"Scanning {len(uncached)} items..."))
                for i, it in enumerate(uncached):
                    if monitor.abortRequested() or not xbmc.getCondVisibility("Window.IsActive(videos)"):
                        aborted = True
                        log("Scan stopped early (user left videos window or Kodi exiting); saving partial cache")
                        break
                    fp = it["file"]
                    item_cache[fp] = _resolve_item_composers(it, is_tv)
                    if i % 15 == 0:
                        prog.update(int((i + 1) / len(uncached) * 95), ar(f"Scanning {i + 1}/{len(uncached)}"))
                if not aborted:
                    valid_files = {it.get("file") for it in items if it.get("file")}
                    item_cache = {fp: comps for fp, comps in item_cache.items() if fp in valid_files}
                _save_item_cache(kind, item_cache)
            finally:
                prog.close()
            if aborted:
                return

        composers_data = {}
        for it in items:
            filepath = it.get("file", "")
            title = it.get("title", "")
            fn = os.path.basename(filepath.rstrip("/\\"))
            comps = item_cache.get(filepath) or []
            targets = comps if comps else (["Unknown"] if title else [])
            for c in targets:
                bucket = composers_data.setdefault(c, {"titles": [], "files": []})
                if title and title not in bucket["titles"]:
                    bucket["titles"].append(title)
                if fn and fn not in bucket["files"]:
                    bucket["files"].append(fn)

        if not composers_data:
            xbmcgui.Dialog().notification(ar("Composers"), ar("No composers found in library"), xbmcgui.NOTIFICATION_INFO, 2500)
            return

        names = sorted((k for k in composers_data.keys() if k != "Unknown"), key=lambda s: s.lower())
        if "Unknown" in composers_data and composers_data["Unknown"]["titles"]:
            names.insert(0, "Unknown")
        labels = [f"{n} ({len(composers_data[n]['titles'])})" for n in names]
        labels.append("─── Retry Unknowns ───")
        labels.append("─── Refresh all composers ───")

        idx = xbmcgui.Dialog().select(ar("Composer"), labels)
        if idx < 0:
            return
        if idx == len(names):
            log("Retrying Unknown items only")
            cur_cache = _load_item_cache(kind)
            pruned = {fp: comps for fp, comps in cur_cache.items() if comps}
            _save_item_cache(kind, pruned)
            run(force_refresh=False)
            return
        if idx == len(names) + 1:
            log("Manual full refresh requested")
            run(force_refresh=True)
            return

        chosen = names[idx]
        files = composers_data[chosen]["files"]
        rule_list = [
            {
                "field": "path" if is_tv else "filename",
                "operator": "contains" if is_tv else "is",
                "value": [fn],
            }
            for fn in files
        ]
        xsp_obj = {
            "type": key,
            "rules": {"or": rule_list},
            "order": {"direction": "ascending", "method": "sorttitle"},
        }
        url = f"videodb://{key}/titles/?xsp={urllib.parse.quote(json.dumps(xsp_obj, separators=(',', ':')))}"
        log(f"Opening library view for composer: {chosen} ({len(files)} files)")
        xbmc.executebuiltin(f"Container.Update({url},replace)")
    except Exception as exc:
        log(f"error: {exc}")


if __name__ == "__main__":
    run()
