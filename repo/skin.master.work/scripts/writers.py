import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json, sys, urllib.parse, xbmc, xbmcgui
from arabic import ar

def run():
    kind = sys.argv[1] if len(sys.argv) > 1 else "movies"
    is_tv = kind == "tvshows"
    method = "VideoLibrary.GetTVShows" if is_tv else "VideoLibrary.GetMovies"
    key = "tvshows" if is_tv else "movies"
    raw = xbmc.executeJSONRPC(json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":{"properties":["writer"]}}))
    items = json.loads(raw).get("result", {}).get(key, [])
    counts = {}
    for it in items:
        for w in it.get("writer") or []:
            w = w.strip()
            if w:
                counts[w] = counts.get(w, 0) + 1
    if not counts:
        xbmcgui.Dialog().notification(ar("Writers"), ar("No writers found in library"), xbmcgui.NOTIFICATION_INFO, 2500)
        return
    names = sorted(counts.keys(), key=lambda s: s.lower())
    labels = [f"{n} ({counts[n]})" for n in names]
    idx = xbmcgui.Dialog().select(ar("Writer"), labels)
    if idx < 0:
        return
    chosen = names[idx]
    xsp = json.dumps({"type": key, "rules": {"and": [{"field": "writers", "operator": "is", "value": [chosen]}]}, "order": {"direction": "ascending", "method": "sorttitle"}})
    url = f"videodb://{key}/titles/?xsp={urllib.parse.quote(xsp)}"
    xbmc.executebuiltin(f"Container.Update({url})")

if __name__ == "__main__":
    run()
