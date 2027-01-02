# -*- coding: utf-8 -*-
"""MasterWork 3.0.7: the Runtime quick filter (GitHub #35).

Choose a length (shorter than 90 minutes, 2 hours, 2.5 hours, 3 hours) or
enter custom minute values. In the Kodi library the list itself is filtered;
in the list of a video add-on (3.0.7) the list also shows only the films that
fit: MasterWork reads the list and shows the films that fit in its own list
(plugin.py). That needs the add-on to give the runtime of its films.

    RunScript(special://skin/scripts/runtime.py)      the Runtime button in the side panel of a film list
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import urllib.parse

import xbmc
from arabic import AR, ar
import xbmcgui

NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
LIMITS = (90, 120, 150, 180)
T = {
    "heading": ("Runtime", "Speelduur"),
    "shorter": ("Shorter than {0}", "Korter dan {0}"),
    "none": ("No films shorter than {0} in this list", "Geen films korter dan {0} in deze lijst"),
    "unknown": ("This list does not give the runtime of its films", "Deze lijst geeft de speelduur van de films niet door"),
    "found": ("{0} films shorter than {1}", "{0} films korter dan {1}"),
    "custom_min": ("Custom minimum (minutes)...", "Aangepast minimum (minuten)..."),
    "custom_max": ("Custom maximum (minutes)...", "Aangepast maximum (minuten)..."),
    "custom_range": ("Custom range (min – max)...", "Aangepast bereik (min – max)..."),
    "enter_min": ("Enter minimum minutes", "Voer minimum minuten in"),
    "enter_max": ("Enter maximum minutes", "Voer maximum minuten in"),
    "enter_range": ("Enter min and max (min–max)", "Voer min en max in (min–max)"),
}


def tr(key, *args):
    text = ar(T[key][1 if NL else 0])
    return text.format(*args) if args else text


def length(minutes):
    if minutes % 60 == 0:
        hours = minutes // 60
        return (f"{hours} uur" if NL else ar(f"{hours} hour{'s' if hours > 1 else ''}"))
    if minutes < 60 or minutes == 90:
        return f"{minutes} min"
    return (f"{minutes / 60:.1f} uur".replace(".", ",") if NL else ar(f"{minutes / 60:.1f} hours"))


def log(text):
    xbmc.log(f"[skin.master.work] runtime: {text}", xbmc.LOGINFO)


def _numeric(title, default=0):
    """Show a numeric dialog; returns parsed int or default on cancel/invalid.
    Strips non-digits, takes at most 4, clamps to 0–9999."""
    val = xbmcgui.Dialog().numeric(0, title) or ""
    digits = "".join(c for c in val if c.isdigit())[:4]
    if digits:
        return max(0, min(9999, int(digits)))
    return default


def _minutes_for(label_key, default=-1):
    """Show numeric prompt for a single minute value; returns (minutes, ok)."""
    minutes = _numeric(tr(label_key), default)
    ok = minutes > 0  # only "ok" if user typed a positive number
    if not ok:
        log(f"Cancelled/invalid for {label_key}")
    return minutes, ok


def library(limit_min=0, limit_max=1439):
    kind = "tvshows" if xbmc.getCondVisibility("Container.Content(tvshows)") else "movies"
    safe_min = max(0, min(1438, int(limit_min)))
    safe_max = max(safe_min + 1, min(1439, int(limit_max)))
    rules = {"type": kind, "rules": {"and": [
        {"field": "time", "operator": "greaterthan", "value": ["%02d:%02d:00" % divmod(safe_min, 60)]},
        {"field": "time", "operator": "lessthan", "value": ["%02d:%02d:01" % divmod(safe_max, 60)]}]}}
    xbmc.executebuiltin(f"Container.Update(videodb://{kind}/titles/?xsp={urllib.parse.quote(json.dumps(rules))})")


def addon_list(path, min_val, max_val):
    """3.0.7 (#35): the list itself shows only the films that fit (MasterWork's own list of them, in the same view, with all
    their information); Back gives the whole list again. Kodi cannot filter an add-on's list, so MasterWork reads it."""
    if path.startswith("plugin://skin.master.work/?list=runtime"):          # already filtered: filter the original again
        path = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])).get("path", path)
    query = urllib.parse.urlencode({"list": "runtime", "path": path, "min": min_val, "max": max_val})
    log(f"{path} -> {min_val}–{max_val} min")
    xbmc.executebuiltin(f"Container.Update(plugin://skin.master.work/?{query})")


def main():
    prog = xbmcgui.DialogProgressBG()
    try:
        prog.create(tr("heading"), ar("Loading runtime options..."))
        path = xbmc.getInfoLabel("Container.FolderPath")
        presets = [tr("shorter", length(m)) for m in LIMITS]
        custom_options = [
            tr("custom_min"),
            tr("custom_max"),
            tr("custom_range"),
        ]
        menu = presets + custom_options
        prog.close()
        pick = xbmcgui.Dialog().select(tr("heading"), menu)
        if pick < 0:
            return

        # Preset: shorter than N minutes
        if 0 <= pick < len(LIMITS):
            limit = LIMITS[pick]
            if path.startswith(("videodb://", "library://")):
                library(0, limit)
            else:
                addon_list(path, 0, limit)
            return

        # Custom minimum: films >= N minutes
        if pick == len(LIMITS):
            mins, ok = _minutes_for("enter_min")
            if not ok:
                return
            if path.startswith(("videodb://", "library://")):
                library(mins, 9999)
            else:
                addon_list(path, mins, 9999)
            return

        # Custom maximum: films < N minutes
        if pick == len(LIMITS) + 1:
            maxs, ok = _minutes_for("enter_max")
            if not ok:
                return
            if path.startswith(("videodb://", "library://")):
                library(0, maxs)
            else:
                addon_list(path, 0, maxs)
            return

        # Custom range: min – max minutes
        if pick == len(LIMITS) + 2:
            mins = _numeric(tr("enter_min"), default=-1)
            if mins < 0:
                return
            maxs = _numeric(tr("enter_max"), default=-1)
            if maxs < 0:
                return
            if mins > maxs:
                xbmcgui.Dialog().notification(
                    tr("heading"),
                    f"Invalid range ({mins}–{maxs} min): minimum must be less than maximum",
                    xbmcgui.NOTIFICATION_WARNING,
                    3000,
                )
                return
            if path.startswith(("videodb://", "library://")):
                library(mins, maxs)
            else:
                addon_list(path, mins, maxs)
            return
    finally:
        prog.close()


if __name__ == "__main__":
    main()
