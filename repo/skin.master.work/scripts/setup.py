# -*- coding: utf-8 -*-
"""MasterWork: setup assistant - the most important settings and logins, step by step.

    RunScript(special://skin/scripts/setup.py)          open it (Settings > MasterWork > Setup assistant)
    RunScript(special://skin/scripts/setup.py,first)    from Home: only the very first time (Skin.String masterwork.setup.done)

Every step says what it is for, shows how it stands right now (green tick / orange note) and has buttons that set it
up. The state is looked at again every two seconds, so after linking Trakt or installing an add-on the tick appears
by itself. Nothing is required: every step can be skipped, and the assistant can be opened again later.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import urllib.parse
import sys
import threading
import traceback
import xml.etree.ElementTree as ET

import xbmcvfs

import direct
import info
import xbmc
from arabic import AR, ar
import xbmcaddon
import xbmcgui

NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
DONE = "masterwork.setup.done"
GREEN, ORANGE, GREY = "FF4CC38A", "FFE8A33D", "FF8A96A3"
RELOAD = {"skin": False}


def t(en, nl):
    return nl if NL else ar(en)


def log(text):
    xbmc.log(f"[skin.master.work] setup: {text}", xbmc.LOGINFO)


def cond(text):
    return xbmc.getCondVisibility(text)


def rpc(method, params=None):
    request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(request))).get("result")
    except Exception as error:  # noqa: BLE001
        log(f"{method}: {error}")
        return None


def setting(addon_id, key):
    if not cond(f"System.HasAddon({addon_id})"):
        return ""
    try:
        return xbmcaddon.Addon(addon_id).getSetting(key)
    except Exception:  # noqa: BLE001 - not installed
        return ""


def has(addon_id):
    return cond(f"System.HasAddon({addon_id})")


def install(addon_id):
    xbmc.executebuiltin(f"InstallAddon({addon_id})")


def run(builtin):
    xbmc.executebuiltin(builtin)


# ----------------------------------------------------------------------------- the steps
# each: key, icon, title, body, status() -> (state 'ok' | 'todo' | 'info', text), actions() -> [(label, function)]

def _find_or_make_tab(m, icon_name, label_text, default_action):
    """Find existing tab by icon/label or insert a new one at index 2."""
    for tb in m.tabs:
        if tb.get("icon") == icon_name or tb.get("label") == label_text:
            return tb
    tb = {"label": label_text, "icon": icon_name, "action": default_action, "widgets": [], "actionlabel": ""}
    m.tabs.insert(min(2, len(m.tabs)), tb)
    return tb


def st_welcome():
    try:
        done = xbmc.getInfoLabel(f'Skin.String({DONE})')
        if done == "1":
            return "ok", t("Setup already done", "Instellen al gedaan")
        return "info", t("Continue the setup or skip directly to the Home screen", "Ga door met de setup of ga direct naar het Home-scherm")
    except Exception as error:  # noqa: BLE001
        return "info", ""


def ac_welcome():
    def minimal():
        """Reset skin settings, set up a minimal Home/Movies/TV layout, then close."""
        global _WIDGETS_EDITED
        _WIDGETS_EDITED = True
        import menu
        run("Skin.Reset(masterwork.posters.small)")
        run("Skin.Reset(masterwork.focus.calm)")
        run("Skin.Reset(masterwork.lite)")
        run("Skin.Reset(masterwork.lazy.off)")
        run("Skin.Reset(masterwork.posterlabels.hide)")
        run("Skin.SetBool(masterwork.intro.off)")
        run("Skin.SetBool(masterwork.introsound.off)")
        run("Skin.Reset(masterwork.accent)")
        m = menu.Menu()
        if not m.tabs:
            m.tabs, start_idx = menu.plain_tabs()
            m.start = m.tabs[start_idx - 1]
        # Home: Recently Added Movies (poster) + Recently Added Episodes (land)
        h = _find_or_make_tab(m, "icons/home.png", t("Home", "Home"), menu.SHOW_WIDGETS)
        h["widgets"] = [
            {"label": t("Recently Added Movies", "Onlangs Toegevoegde Films"), "path": "videodb://recentlyaddedmovies/", "style": "poster", "sort": "auto", "limit": "", "timg": "", "bg": "", "notitle": ""},
            {"label": t("Recently Added Episodes", "Onlangs Toegevoegde Afleveringen"), "path": "videodb://recentlyaddedepisodes/", "style": "land", "sort": "auto", "limit": "", "timg": "", "bg": "", "notitle": ""},
        ]
        # Movies: Recently Added Movies (poster)
        mv = _find_or_make_tab(m, "icons/movies.png", t("Movies", "Films"), menu.videos("videodb://movies/titles/"))
        mv["widgets"] = [
            {"label": t("Recently Added Movies", "Onlangs Toegevoegde Films"), "path": "videodb://recentlyaddedmovies/", "style": "poster", "sort": "auto", "limit": "", "timg": "", "bg": "", "notitle": ""},
        ]
        # TV Shows: Recently Added Episodes (land)
        tv = _find_or_make_tab(m, "icons/tv.png", t("TV Shows", "TV Shows"), menu.videos("videodb://tvshows/titles/"))
        tv["widgets"] = [
            {"label": t("Recently Added Episodes", "Onlangs Toegevoegde Afleveringen"), "path": "videodb://recentlyaddedepisodes/", "style": "land", "sort": "auto", "limit": "", "timg": "", "bg": "", "notitle": ""},
        ]
        run("Skin.Reset(masterwork.posterlabels.hide)")
        run("Skin.Reset(masterwork.ok.movie.page)")
        run("Skin.Reset(masterwork.ok.episode.page)")
        run("RunScript(special://skin/scripts/settings.py,selectaction_sync)")
        run("RunScript(special://skin/scripts/settings.py,sync)")
        run("RunScript(special://skin/scripts/settings.py,selectaction_sync)")
        xbmc.executebuiltin('Skin.SetString(masterwork.setup.done,"1")', True)
        m.save()
        RELOAD["skin"] = True
        xbmc.executebuiltin("Dialog.Close(all,true)")

    return [(t("Minimal Setup", "Minimale Setup"), minimal)]


def st_keys():
    import omdb, info
    omdb_key = omdb.key()
    mdb_key = omdb.mdb_key()
    tmdb_path = info.TMDB_KEYFILES[0]
    tmdb_key = info._read_key(tmdb_path)
    marks = []
    for label, key in [("OMDb", omdb_key), ("MDBList", mdb_key), ("TMDb", tmdb_key)]:
        marks.append(f"{label} {'✓' if key else '—'}")
    state = "ok" if any([omdb_key, mdb_key, tmdb_key]) else "info"
    return state, "  ·  ".join(marks)


def ac_keys():
    import omdb, info
    def enter_omdb():
        import omdb
        omdb.set_key()
    def enter_mdb():
        import omdb
        omdb.set_mdb_key()
    def enter_tmdb():
        import info
        info.set_tmdb_key()
    def by_phone():
        import accounts
        accounts.by_phone()
        accounts.settle()
    def manager():
        import accounts
        accounts.manager()
    actions = [(t("Enter keys with your phone", "Sleutels invullen met je telefoon"), by_phone),
               (t("Accounts manager", "Accountbeheer"), manager)]
    if not omdb.key():
        actions.append((t("OMDb key", "OMDb-sleutel"), enter_omdb))
    else:
        actions.append((t("OMDb key", "OMDb-sleutel"), enter_omdb))
    if not omdb.mdb_key():
        actions.append((t("MDBList key", "MDBList-sleutel"), enter_mdb))
    else:
        actions.append((t("MDBList key", "MDBList-sleutel"), enter_mdb))
    if not info._read_key(info.TMDB_KEYFILES[0]):
        actions.append((t("TMDb key", "TMDb-sleutel"), enter_tmdb))
    else:
        actions.append((t("TMDb key", "TMDb-sleutel"), enter_tmdb))
    return actions


_ACTIVE_WIZARD = {"inst": None}
_AUTHORS_CHOICE_RUNNING = False
_WIDGETS_EDITED = False


def artwork_details():
    """Read-only check of special://profile/advancedsettings.xml for:
    <imageres>, <fanartres>, <imagescalingalgorithm> (optional), <imagequalityjpeg> (optional).
    Returns (state, headline, found_text, missing_text)."""
    tags = ("imageres", "fanartres", "imagescalingalgorithm", "imagequalityjpeg")
    opt = {"imagescalingalgorithm", "imagequalityjpeg"}

    def _fmt_missing(names):
        if not names:
            return ""
        parts = [f"<{n}> (optional)" if n in opt else f"<{n}>" for n in names]
        return t("Missing tags: ", "Ontbrekende tags: ") + ", ".join(parts)

    path = "special://profile/advancedsettings.xml"
    if not xbmcvfs.exists(path):
        return (
            "missing",
            t("advancedsettings.xml not found", "advancedsettings.xml niet gevonden"),
            "",
            _fmt_missing(tags),
        )
    try:
        fh = xbmcvfs.File(path)
        raw = fh.read()
        fh.close()
        root = ET.fromstring(raw)
        found_pairs = []
        found_names = set()
        for tag in tags:
            el = next(root.iter(tag), None)
            if el is not None:
                found_names.add(tag)
                val = (el.text or "").strip() or "(empty)"
                found_pairs.append((tag, val))
        missing = [n for n in tags if n not in found_names]
        if not found_pairs:
            return (
                "partial",
                t("advancedsettings.xml found (recommended and optional tags not found)", "advancedsettings.xml gevonden (aanbevolen en optionele tags niet gevonden)"),
                "",
                _fmt_missing(tags),
            )
        found_line = "  ·  ".join(f"<{k}>: {v}" for k, v in found_pairs)
        return (
            "ok",
            t("advancedsettings.xml found", "advancedsettings.xml gevonden"),
            found_line,
            _fmt_missing(missing),
        )
    except Exception as error:  # noqa: BLE001
        log(f"artwork_details parse error: {error}")
        return (
            "partial",
            t("advancedsettings.xml found (could not parse XML)", "advancedsettings.xml gevonden (XML kon niet gelezen worden)"),
            "",
            _fmt_missing(tags),
        )


def artwork_status():
    state, headline, _found, _missing = artwork_details()
    return state, headline


def st_artwork():
    state, headline, found_line, missing_line = artwork_details()
    wiz = _ACTIVE_WIZARD.get("inst")
    if wiz is not None:
        wiz.setProperty("art_state", state)
        wiz.setProperty("art_headline", headline)
        wiz.setProperty("art_found", found_line)
        wiz.setProperty("art_missing", missing_line)
    return ("ok" if state == "ok" else "info"), headline


def ac_artwork():
    return [(t("Re-check File", "Bestand opnieuw controleren"), lambda: _ACTIVE_WIZARD["inst"].refresh() if _ACTIVE_WIZARD["inst"] else None)]


def st_widgets():
    counts = []
    # Simpler: count via menu module
    try:
        import menu
        m = menu.Menu()
        for tab in m.tabs:
            lbl = tab.get("label", "")
            if lbl == t("Home", "Home"):
                counts.append(f"{len(tab['widgets'])}/{menu.NWIDGETS}")
            elif lbl == t("Movies", "Films"):
                counts.append(f"{len(tab['widgets'])}/10")
            elif lbl == t("TV Shows", "TV Shows"):
                counts.append(f"{len(tab['widgets'])}/10")
        return ("info", "  ·  ".join(counts) if counts else t("No widgets configured yet", "Nog geen widgets ingesteld"))
    except Exception as error:  # noqa: BLE001
        log(f"st_widgets: {error}")
        return ("info", "")


def ac_widgets():
    import menu

    def _ensure_menu():
        m = menu.Menu()
        if not m.tabs:
            m.tabs, start_idx = menu.plain_tabs()
            m.start = m.tabs[start_idx - 1]
        return m

    def authors_choice():
        found = menu.abukarim_tabs()                    # the ABUKARIM menu: its own tabs and rows, as they are in the file
        if found:
            lines = []
            for tab in found[0]:
                lines += [f"[B]{tab['label']}[/B]"] + [f"   {n}. {w['label']}" for n, w in enumerate(tab["widgets"], start=1)] + [""]
            xbmcgui.Dialog().textviewer(t("MasterWork Default Widgets Guide", "MasterWork Standaard Widget-gids"), "\n".join(lines))
            return
        home_widgets = [
            ("1", t("Recently Added Movies", "Onlangs Toegevoegde Films"), "skin.helper", t("Recently Added", "Onlangs Toegevoegd"), "9999"),
            ("2", t("Recently Added Episodes", "Onlangs Toegevoegde Afleveringen"), "skin.helper", t("Recently Added", "Onlangs Toegevoegd"), "10"),
            ("3", t("Popular Movies", "Populaire Films"), "TMDB Helper", "auto"),
            ("4", t("Horror Movies", "Horrorfilms"), "XSP", "random"),
            ("5", t("Horror Best", "Horror Best"), "TMDB Helper", "auto"),
            ("6", t("Mystery Movies", "Mysteryfilms"), "XSP", "random"),
            ("7", t("Popular Mystery Movies", "Populaire Mysteryfilms"), "TMDB Helper", "auto"),
            ("8", t("Mystery TV Shows", "Mystery Series"), "XSP", "random"),
            ("9", t("Award Winning", "Award Winnaars"), "TMDB Helper", "auto"),
            ("10", t("Random Movies", "Willekeurige Films"), "XSP", "random"),
            ("11", t("Random TV Shows", "Willekeurige Series"), "XSP", "random"),
            ("12", t("Tags", "Labels"), "VideoDB", "9999"),
            ("13", t("Collections", "Collecties"), "VideoDB", "random"),
            ("14", t("Romance", "Romantiek"), "XSP", "random"),
            ("15", t("Comedy", "Komiek"), "XSP", "random"),
        ]
        movies_widgets = [
            ("1", t("Continue Watching for You", "Ga Door voor Jou"), "VideoDB", t("In Progress", "Bezig")),
            ("2", t("Recently Added", "Nieuw Toegevoegd"), "VideoDB", t("Recently Added", "Onlangs Toegevoegd")),
            ("3", t("Horror", "Horror"), "XSP", "random"),
            ("4", t("Thriller", "Thriller"), "XSP", "random"),
            ("5", t("Kids & Animated", "Kinderen & Geanimeerd"), "XSP", "random"),
            ("6", t("Directors", "Regisseurs"), "MasterWork", "random"),
            ("7", t("Writers", "Schrijvers"), "MasterWork", "random"),
            ("8", t("Genres", "Genres"), "VideoDB", "random"),
            ("9", t("Tags", "Labels"), "VideoDB", "random"),
            ("10", t("Sets", "Collecties"), "VideoDB", "random"),
        ]
        tv_widgets = [
            ("1", t("Continue Watching for You", "Ga Door voor Jou"), "VideoDB", t("In Progress", "Bezig")),
            ("2", t("Recently Added TV Shows", "Nieuw Toegevoegd TV"), "XSP/Playlist", "9999"),
            ("3", t("Recently Added Episodes", "Nieuwe Afleveringen"), "VideoDB", "9999"),
            ("4", t("Popular & Trending", "Populair & Trending"), "TMDB Helper", "auto"),
            ("5", t("Bingeworthy Shows", "Binge-Watch Series"), "XSP", "rating"),
            ("6", t("Horror TV", "Horror Series"), "XSP", "random"),
            ("7", t("Underrated & Hidden Gems", "Ondergewaardeerd & Verborgen Schatten"), "TMDB Helper", "auto"),
            ("8", t("We're Waiting\u2026", "We're Waiting\u2026"), "XSP", "dateadded"),
            ("9", t("Top Rated TV", "Hoogst Gewaardeerde Series"), "TMDB Helper", "auto"),
            ("10", t("Random TV Shows", "Willekeurige Series"), "XSP", "random"),
        ]
        lines = []
        lines.append("=" * 70)
        lines.append("MasterWork Default Widgets Guide / Widget Gids")
        lines.append("=" * 70)
        lines.append("")
        lines.append(f"  Home Tabs: {len(home_widgets)} Default Widgets")
        lines.append("-" * 40)
        lines.append(f"  {'#':<3} {'Widget Name':<32} {'Source':<14} {'Sort':<10}")
        lines.append(f"  {'-'*3} {'-'*32} {'-'*14} {'-'*10}")
        for _w in home_widgets:
            lines.append(f"  {_w[0]:<3} {_w[1]:<32} {_w[2]:<14} {_w[3]:<10}")
        lines.append("")
        lines.append(f"  Movies Tab: {len(movies_widgets)} Default Widgets")
        lines.append("-" * 40)
        lines.append(f"  {'#':<3} {'Widget Name':<32} {'Source':<14} {'Sort':<10}")
        lines.append(f"  {'-'*3} {'-'*32} {'-'*14} {'-'*10}")
        for _w in movies_widgets:
            lines.append(f"  {_w[0]:<3} {_w[1]:<32} {_w[2]:<14} {_w[3]:<10}")
        lines.append("")
        lines.append(f"  TV Shows Tab: {len(tv_widgets)} Default Widgets")
        lines.append("-" * 40)
        lines.append(f"  {'#':<3} {'Widget Name':<32} {'Source':<14} {'Sort':<10}")
        lines.append(f"  {'-'*3} {'-'*32} {'-'*14} {'-'*10}")
        for _w in tv_widgets:
            lines.append(f"  {_w[0]:<3} {_w[1]:<32} {_w[2]:<14} {_w[3]:<10}")
        lines.append("")
        lines.append("=" * 70)
        lines.append(t("Total: 35 default widgets across 3 tabs.", "Totaal: 35 standaard widgets over 3 tabs."))
        lines.append("=" * 70)
        text = "\n".join(lines)
        try:
            xbmcgui.Dialog().textviewer(t("MasterWork Default Widgets Guide", "MasterWork Standaard Widget-gids"), text)
        except Exception:  # noqa: BLE001
            try:
                xbmcgui.Dialog().ok(
                    "MasterWork",
                    t("Widget guide:\n\n" + text, "Widget gids:\n\n" + text),
                )
            except Exception:  # noqa: BLE001
                pass

    def configure_home():
        global _WIDGETS_EDITED
        _WIDGETS_EDITED = True
        m = _ensure_menu()
        tab = _find_or_make_tab(m, "icons/home.png", t("Home", "Home"), menu.SHOW_WIDGETS)
        menu.edit_widgets(m, tab)
        m.save()
        RELOAD["skin"] = True

    def configure_movies():
        global _WIDGETS_EDITED
        _WIDGETS_EDITED = True
        m = _ensure_menu()
        tab = _find_or_make_tab(m, "icons/movies.png", t("Movies", "Films"), menu.videos("videodb://movies/titles/"))
        menu.edit_widgets(m, tab)
        m.save()
        RELOAD["skin"] = True

    def configure_tv():
        global _WIDGETS_EDITED
        _WIDGETS_EDITED = True
        m = _ensure_menu()
        tab = _find_or_make_tab(m, "icons/tv.png", t("TV Shows", "TV Shows"), menu.videos("videodb://tvshows/titles/"))
        menu.edit_widgets(m, tab)
        m.save()
        RELOAD["skin"] = True

    return [
        (t("Author's Choice (One-Click)", "Auteurskeuze (Eén-klik)"), authors_choice),
        (t("Configure Home Widgets (15)", "Home-widgets instellen (15)"), configure_home),
        (t("Configure Movies Widgets (10)", "Films-widgets instellen (10)"), configure_movies),
        (t("Configure TV Shows Widgets (10)", "TV Shows-widgets instellen (10)"), configure_tv),
    ]


def st_appearance():
    font = xbmc.getInfoLabel("Skin.Font") or "Default"
    accent = xbmc.getInfoLabel("Skin.String(masterwork.accent.label)") or t("Not set", "Niet ingesteld")
    header = xbmc.getInfoLabel("Skin.String(masterwork.header.label)") or t("Show full", "Volledig tonen")
    menubar = xbmc.getInfoLabel("Skin.String(masterwork.menubar.corner)") or t("left", "links")
    focuser = xbmc.getInfoLabel("Skin.String(PosterRingLabel)") or xbmc.getInfoLabel("Skin.String(PosterRingMode)") or t("Gradient", "Gradient")
    flagstyle = xbmc.getInfoLabel("Skin.String(masterwork.flagstyle.label)") or ""
    flagfill = xbmc.getInfoLabel("Skin.String(masterwork.flagfill)")
    aspectfmt = xbmc.getInfoLabel("Skin.String(masterwork.aspectformat)")
    flagstyle_text = t("All tintable", "Alle tintbaar") if flagstyle == "all" else (flagstyle or t("black", "zwart"))
    flagfill_text = t("Solid", "Massief") if flagfill == "solid" else t("Gradient", "Gradient")
    aspect_text = t("Decimal", "Decimaal") if aspectfmt == "dec" else t("Ratio", "Ratio")
    remember = t("Off", "Uit") if cond("Skin.HasSetting(masterwork.view.remember.off)") else t("On", "Aan")
    ratings = t("Hidden", "Verborgen") if cond("Skin.HasSetting(masterwork.info.hideratings)") else t("Visible", "Zichtbaar")
    labels = t("Hidden", "Verborgen") if cond("Skin.HasSetting(masterwork.posterlabels.hide)") else t("Visible", "Zichtbaar")
    oled = t("On", "Aan") if cond("Skin.HasSetting(masterwork.amoled)") else t("Off", "Uit")
    return ("info", f"  ·  ".join([
        t(f"OLED Mode: {oled}", f"OLED-modus: {oled}"),
        t(f"Font: {font}", f"Lettertype: {font}"),
        t(f"Accent: {accent}", f"Accent: {accent}"),
        t(f"Header: {header}", f"Koptekst: {header}"),
        t(f"Menu Bar: {menubar}", f"Menubalk: {menubar}"),
        t(f"Focus Ring: {focuser}", f"Focusring: {focuser}"),
        t(f"Flags Style: {flagstyle_text}", f"Vlaggenstijl: {flagstyle_text}"),
        t(f"Flag Fill: {flagfill_text}", f"Vlagvulling: {flagfill_text}"),
        t(f"Aspect Format: {aspect_text}", f"Aspectformaat: {aspect_text}"),
        t(f"Remember View: {remember}", f"Weergave onthouden: {remember}"),
        t(f"Show Ratings: {ratings}", f"Beoordelingen tonen: {ratings}"),
        t(f"Labels under Posters: {labels}", f"Labels onder posters: {labels}"),
    ]))


def ac_appearance():
    font = xbmc.getInfoLabel("Skin.Font") or "Default"
    accent = xbmc.getInfoLabel("Skin.String(masterwork.accent.label)") or t("Not set", "Niet ingesteld")
    header = xbmc.getInfoLabel("Skin.String(masterwork.header.label)") or t("Show full", "Volledig tonen")
    menubar = xbmc.getInfoLabel("Skin.String(masterwork.menubar.corner)") or t("left", "links")
    focuser = xbmc.getInfoLabel("Skin.String(PosterRingLabel)") or xbmc.getInfoLabel("Skin.String(PosterRingMode)") or t("Gradient", "Gradient")
    flagstyle = xbmc.getInfoLabel("Skin.String(masterwork.flagstyle.label)") or ""
    flagstyle_text = t("All tintable", "Alle tintbaar") if flagstyle == "all" else (flagstyle or t("black", "zwart"))
    flagfill_text = t("Solid", "Massief") if xbmc.getInfoLabel("Skin.String(masterwork.flagfill)") == "solid" else t("Gradient", "Gradient")
    aspect_text = t("Decimal", "Decimaal") if xbmc.getInfoLabel("Skin.String(masterwork.aspectformat)") == "dec" else t("Ratio", "Ratio")
    remember = t("Off", "Uit") if cond("Skin.HasSetting(masterwork.view.remember.off)") else t("On", "Aan")
    ratings = t("Hidden", "Verborgen") if cond("Skin.HasSetting(masterwork.info.hideratings)") else t("Visible", "Zichtbaar")
    labels = t("Hidden", "Verborgen") if cond("Skin.HasSetting(masterwork.posterlabels.hide)") else t("Visible", "Zichtbaar")
    oled = t("On", "Aan") if cond("Skin.HasSetting(masterwork.amoled)") else t("Off", "Uit")

    def _toggle(setting_id):
        xbmc.executebuiltin(f"Skin.ToggleSetting({setting_id})")
        xbmc.sleep(100)

    return [
        {"title": t("OLED Mode", "OLED-modus"),
         "desc": t("Pure black pixels for true AMOLED displays", "Puur zwarte pixels voor echte AMOLED-schermen"),
         "value": oled,
         "is_bool": True,
         "callback": lambda: (_toggle("masterwork.amoled"), run("RunScript(special://skin/scripts/settings.py,sync)"), RELOAD.update({"skin": True}))},
        {"title": t("Show Header", "Koptekst tonen"),
         "desc": t("Full or minimal header style", "Volledige of minimale koptekststijl"),
         "value": header,
         "callback": lambda: run("RunScript(special://skin/scripts/settings.py,header)")},
        {"title": t("Menu Bar Position", "Menubalkpositie"),
         "desc": t("Top-left, top-right, bottom-left, or bottom-right", "Links-boven, rechts-boven, links-onder of rechts-onder"),
         "value": menubar,
         "callback": lambda: run("RunScript(special://skin/scripts/settings.py,menubar)")},
        {"title": t("Skin Font", "Skin-lettertype"),
         "desc": t("Default, iMWriting, iMWritingPropo, iMWritingMono, or Inter", "Default, iMWriting, iMWritingPropo, iMWritingMono of Inter"),
         "value": font,
         "callback": lambda: run("RunScript(special://skin/scripts/fontcycle.py)")},
        {"title": t("Accent Color", "Accentkleur"),
         "desc": t("Primary highlight color for focus and selection", "Primaire accentkleur voor focus en selectie"),
         "value": accent,
         "callback": lambda: run("RunScript(special://skin/scripts/settings.py,accent)")},
        {"title": t("Focus Ring Style", "Focusringstijl"),
         "desc": t("Gradient, solid, outline, or animated", "Gradient, massief, omtrek of geanimeerd"),
         "value": focuser,
         "callback": lambda: run("RunScript(special://skin/scripts/posterring.py)")},
        {"title": t("Media Flags Style", "Mediabijlstijl"),
         "desc": t("All tintable, legacy, or black & white", "Alle tintbaar, legacy of zwart-wit"),
         "value": flagstyle_text,
         "callback": lambda: run("RunScript(special://skin/scripts/flagstyle.py)")},
        {"title": t("Media Flag Fill", "Mediabijlvulling"),
         "desc": t("Solid colour or gradient fill", "Effen kleur of gradientvulling"),
         "value": flagfill_text,
         "callback": lambda: run("RunScript(special://skin/scripts/flagfill.py)")},
        {"title": t("Aspect Flag Format", "Aspect-vlagformaat"),
         "desc": t("Decimal or ratio format for aspect indicators", "Decimaal of ratio-formaat voor aspectindicatoren"),
         "value": aspect_text,
         "callback": lambda: run("RunScript(special://skin/scripts/aspectformat.py)")},
        {"title": t("Remember View per Kind", "Weergave per soort onthouden"),
         "desc": t("Restore the last view mode for each media library", "Herstel de laatste weergavemodus voor elke mediabibliotheek"),
         "value": remember,
         "is_bool": True,
         "callback": lambda: _toggle("masterwork.view.remember.off")},
        {"title": t("Show Ratings", "Beoordelingen tonen"),
         "desc": t("Display star ratings on media info panels", "Toon sterrenbeoordelingen op mediainfopanelen"),
         "value": ratings,
         "is_bool": True,
         "callback": lambda: _toggle("masterwork.info.hideratings")},
        {"title": t("Labels Under Posters", "Labels onder posters"),
         "desc": t("Show title labels below poster thumbnails", "Toon titelletellers onder posterminiaturen"),
         "value": labels,
         "is_bool": True,
         "callback": lambda: _toggle("masterwork.posterlabels.hide")},
    ]


STEPS = [
    ("welcome", "icons/sparkle.png", ("Welcome", "Welkom"),
     ("Welcome to MasterWork. \n\nThis setup is here to get you going with the skin as quickly as possible. There are opinionated author defaults loaded in, or a minimal setup with two default Kodi widgets, Recently Added Movies and Recently Added Episodes, that get populated if you choose minimal setup. You can run the setup (and its individual parts) anytime from the settings, however keep in mind it will overwrite whatever you have currently set for your home screen.\n\nThe setup takes you through setting up your free OMDb or MDBList or TMDb API keys so it can fetch ratings and artwork and metadata from other platforms like Rotten Tomatoes and Metacritic. If those are not important to you, feel free to skip the keys and leave the fields empty. After that, you can set up your home by modifying the in-built widgets, and have up to 15 widgets for your home screen, 10 for TV and Movies each. It is recommended to have a video add-on like TMDb Helper to help you set up more widgets than what Kodi natively offers. The author's defaults use TMDb Helper to set up a few widgets, which will not be set up if TMDb Helper is not installed. The final screen will give you quick access to the most impactful skin appearance settings so you can be ready to go with minimal tinkering.",
      "Welkom bij MasterWork. In een paar stappen zetten we het belangrijkste klaar: API-sleutels voor ratings en "
      "metadata en je eigen bibliotheek.\n\nBij elke stap zie je meteen hoe het nu staat. Wat je niet "
      "gebruikt, sla je gewoon over. Je kunt deze assistent later opnieuw openen: Instellingen > MasterWork > Setup-assistent."),
     st_welcome, ac_welcome),
    ("artwork", "icons/pictures.png", ("Artwork", "Artwork"),
     ("This is a poster centric skin and there is one crucial setup that I cannot do for you, that you will have to go and do yourself once the setup is done. Kodi usually stores all your artwork in a cached format at a lower resolution and quite compressed to save on storage space, so you will never see your artwork in full quality by default. If you want to see your artwork in full quality, look up the \"advancedsettings\" on the Kodi wiki, and your Kodi data folder, and make a advancedsettings.xml file in your Kodi userdata (on Linux, this is usually ~/.kodi/userdata) folder where you input the two image resolution settings: <imageres>9999</imageres> and <fanartres>9999</fanartres>, with proper formatting. it is also suggested to set <imagescalingalgorithm>lanczos</imagescalingalgorithm> and <imagequalityjpeg>0</imagequalityjpeg> for sharper images with the highest quality so that all your artwork loads at maximum resolution. \n\nThis is NOT recommended for devices with low storage, because large libraries with hundreds or thousands of pieces of media can quickly bloat the thumbnail cache to tens of gigabytes and require manual cleanup frequently. Only choose to do this if you want to see your artwork in full resolution and have the space, or don't mind manual cleanup. You can also choose to set values lower than 9999 to a resolution you find acceptable. I leave that up to you.",
      "Kies je posterlay-out (Portret of Landschap) en stel je artwork-resolutie in advancedsettings.xml in voor de "
      "best mogelijke visuele kwaliteit.\n\nKlik op 'Wiki-handleiding openen' voor stap-voor-stap instructies over "
      "het instellen van je mediarezolutie-instellingen."),
     st_artwork, ac_artwork),
    ("keys", "icons/key.png", ("API Keys", "API-sleutels"),
     ("Ratings and metadata come from external services. OMDb and MDBList provide ratings and movie data. TMDb (The "
      "Movie Database) supplies posters, logos, cast, studios and trailers. Get free keys by creating an account on "
      "each service and copying the API key.\n\nSet each key below — you can always change it later in Skin settings.",
      "Ratings en metadata komen van externe diensten. OMDb en MDBList leveren ratings en filminformatie. TMDb (The "
      "Movie Database) levert posters, logo's, acteurs, studio's en trailers. Verkrijg gratis sleutels door een account "
      "aan te maken op elke dienst en de API-sleutel te kopiëren.\n\nStel hieronder elke sleutel in — je kunt hem later "
      "altijd wijzigen in Skin-instellingen."),
     st_keys, ac_keys),
    ("widgets", "icons/widgets.png", ("Home & Widgets", "Home & Widgets"),
     ("Set up your Home screen (up to 15 widgets), Movies (up to 10), and TV Shows (up to 10):\n\n"
      "Author's Choice: Cheatsheet of the default Home layout.\n"
      "Configure: Recommended to use a video add-on of your choice if you don't like Kodi's native options - "
      "browse to any add-on folder (such as TMDb popular or genre pages), name it, and choose Portrait or Landscape art.",
      "Stel je Home-scherm in (tot 15 widgets), Films (tot 10) en TV Shows (tot 10):\n\n"
      "Auteurskeuze: E\u00e9n-klik instelling van de aanbevolen Home-lay-out.\n"
      "Instellen: Aanbevolen om een videoadd-on van je keuze te gebruiken als je de native Kodi-opties niet "
      "leuk vindt - blader naar een add-on-map (zoals TMDb populairst of genrepagina's), geef het een naam, "
      "en kies voor Portret of Landschap art."),
     st_widgets, ac_widgets),
    ("appearance", "icons/palette.png", ("Appearance", "Weergave"),
     ("Quickly customize your skin look before finishing:\n\n"
      "OLED Mode\n"
      "Skin Font (Default, iMWriting, iMWritingPropo, iMWritingMono, Inter)\n"
      "Accent Color\n"
      "Labels Under Posters\n\n"
      "Click Done when you're ready. You can re-open this wizard anytime from Skin settings.",
      "Pas je skinkleur snel aan voor je afsluit:\n\n"
      "OLED-modus\n"
      "Skin-lettertype (Default, iMWriting, iMWritingPropo, iMWritingMono, Inter)\n"
      "Accentkleur\n"
      "Labels onder posters\n\n"
      "Klaar als je klaar bent. Je kunt deze wizard altijd opnieuw openen via Skin-instellingen."),
     st_appearance, ac_appearance),

]

_DEFERRED = {"fn": None, "step": 0}

class Setup(xbmcgui.WindowXMLDialog):
    def __init__(self, *args, **kwargs):
        self.initial_step = kwargs.pop("initial_step", 0)
        super().__init__(*args, **kwargs)
        self.step = self.initial_step
        self.actions = []
        self.closing = False
        self.lock = threading.Lock()

    def onInit(self):
        _ACTIVE_WIZARD["inst"] = self
        self.setProperty("heading", t("Set up MasterWork", "MasterWork instellen"))
        self.items = []
        for key, icon, title, _body, _st, _ac in STEPS:
            li = xbmcgui.ListItem(ar(title[1 if NL else 0]))
            li.setArt({"icon": icon})
            self.items.append(li)
        self.getControl(100).addItems(self.items)
        self.show_step(self.initial_step)
        threading.Thread(target=self.watch, daemon=True).start()

    # ----------------------------------------------------------------- drawing
    def show_step(self, index):
        self.step = max(0, min(index, len(STEPS) - 1))
        key, _icon, title, body, _st, _ac = STEPS[self.step]
        self.setProperty("is_welcome", "1" if self.step == 0 else "")
        self.setProperty("stepno", t(f"Step {self.step + 1} of {len(STEPS)}", f"Stap {self.step + 1} van {len(STEPS)}"))
        self.setProperty("title", ar(title[1 if NL else 0]))
        self.setProperty("body", ar(body[1 if NL else 0]))
        self.setProperty("prev", t("Back", "Vorige") if self.step else "")
        last = self.step == len(STEPS) - 1
        self.setProperty("next", t("Finish", "Klaar") if last else (t("Start Full Setup", "Volledige setup starten") if self.step == 0 else t("Next", "Volgende")))
        self.setProperty("later", "" if last else t("Set up later", "Later instellen"))
        for n, li in enumerate(self.items):
            li.setProperty("current", "1" if n == self.step else "")
        self.getControl(100).selectItem(self.step)
        self.refresh()
        self.setFocusId(350 if self.actions else 402)

    def refresh(self):
        """Status of every step (ticks in the list) and the buttons of this step."""
        with self.lock:
            for n, (_k, _i, _t, _b, status, _a) in enumerate(STEPS):
                try:
                    state, text = status()
                except Exception as error:  # noqa: BLE001
                    log(f"status {STEPS[n][0]}: {error}")
                    state, text = "info", ""
                self.items[n].setProperty("state", state)
                if n == self.step:
                    self.setProperty("status", text)
                    self.setProperty("statecolor", {"ok": GREEN, "todo": ORANGE}.get(state, GREY))
            try:
                self.actions = STEPS[self.step][5]()[:12]
            except Exception as error:  # noqa: BLE001
                log(f"actions: {error}")
                self.actions = []
            is_appearance = self.step == len(STEPS) - 1 and STEPS[self.step][0] == "appearance"
            for n in range(12):
                if n < len(self.actions):
                    action = self.actions[n]
                    if is_appearance and isinstance(action, dict):
                        self.setProperty(f"act{n + 1}_title", action.get("title", ""))
                        self.setProperty(f"act{n + 1}_desc", action.get("desc", ""))
                        self.setProperty(f"act{n + 1}_val", action.get("value", ""))
                        self.setProperty(f"act{n + 1}_bool", "true" if action.get("is_bool") else "false")
                    else:
                        self.setProperty(f"act{n + 1}", action[0] if isinstance(action, (list, tuple)) else "")
                else:
                    if is_appearance:
                        self.setProperty(f"act{n + 1}_title", "")
                        self.setProperty(f"act{n + 1}_desc", "")
                        self.setProperty(f"act{n + 1}_val", "")
                        self.setProperty(f"act{n + 1}_bool", "false")
                    else:
                        self.setProperty(f"act{n + 1}", "")

    def watch(self):
        """Look again every two seconds: linking Trakt or installing an add-on happens in other windows."""
        monitor = xbmc.Monitor()
        while not self.closing and not monitor.abortRequested():
            if monitor.waitForAbort(2):
                break
            if not self.closing:
                self.refresh()

    # ----------------------------------------------------------------- input
    def onClick(self, control_id):
        if control_id == 100:
            self.show_step(self.getControl(100).getSelectedPosition())
        elif (301 <= control_id <= 312) or (321 <= control_id <= 332):
            n = (control_id - 321) if control_id >= 321 else (control_id - 301)
            if n < len(self.actions):
                action = self.actions[n]
                fn = action["callback"] if isinstance(action, dict) else action[1]
                # Inline actions (Minimal Setup, Re-check File, Toggle booleans, Author's Choice one-click) run directly;
                # actions that open Kodi modal dialogs/scripts close Setup briefly so Kodi's modal stack isn't blocked.
                inline = (
                    self.step == 0
                    or (self.step == 1)
                    or (self.step == 3 and n == 0)
                    or (self.step == 4 and n in (0, 9, 10, 11))
                )
                if inline:
                    try:
                        fn()
                    except Exception as error:  # noqa: BLE001
                        log(f"action: {error}")
                    xbmc.sleep(250)
                    if not self.closing:
                        self.refresh()
                else:
                    _DEFERRED["fn"] = fn
                    _DEFERRED["step"] = self.step
                    self.closing = True
                    self.close()
        elif control_id == 401:
            self.show_step(self.step - 1)
        elif control_id == 402:
            if self.step == len(STEPS) - 1:
                self.finish()
            else:
                self.show_step(self.step + 1)
        elif control_id == 403:
            self.finish(later=True)

    def onAction(self, action):
        if action.getId() in (10, 92):                       # back / previous menu
            self.finish(later=True)

    def finish(self, later=False):
        self.closing = True
        try:
            import menu
            m = menu.Menu()
            if not later and not _WIDGETS_EDITED:
                m.set_defaults()
                m.save()
                RELOAD["skin"] = True
            elif not m.tabs:
                m.set_defaults()
                m.save()
                RELOAD["skin"] = True
        except Exception as error:  # noqa: BLE001
            log(f"finish defaults: {error}")
        xbmc.executebuiltin('Skin.SetString(masterwork.setup.done,"1")', True)
        if later:
            xbmcgui.Dialog().notification("MasterWork", t("Setup assistant: Settings > MasterWork", "Setup-assistent: Instellingen > MasterWork"),
                                          "special://skin/resources/icon.png", 4000, False)
        self.close()


def apply_default_preset():
    """Set exact author defaults for a fresh install."""
    # OFF by default
    run("Skin.Reset(masterwork.lite)")
    run("Skin.SetBool(masterwork.lazy.off)")
    run("Skin.Reset(masterwork.focus.calm)")
    run("Skin.Reset(masterwork.posterlabels.hide)")
    run("Skin.SetBool(masterwork.discart.off)")
    run("Skin.Reset(masterwork.scores.rings)")
    run("Skin.SetBool(masterwork.season.off)")
    run("Skin.Reset(masterwork.tv.groupedseasons)")
    run("RunScript(special://skin/scripts/settings.py,groupedseasons_sync)")
    # ON by default
    run("Skin.Reset(masterwork.tint.off)")
    run("Skin.SetBool(masterwork.fullbackdrop)")
    run("Skin.SetBool(masterwork.fulldate)")
    run("Skin.SetBool(masterwork.ring.thick)")
    run("Skin.SetBool(masterwork.studio.coloured)")
    run("Skin.SetBool(masterwork.ok.movie.page)")
    run("Skin.SetBool(masterwork.ok.episode.page)")
    run("RunScript(special://skin/scripts/settings.py,selectaction_sync)")
    if not cond("Skin.String(masterwork.accent)"):
        run("RunScript(special://skin/scripts/settings.py,sync)")
        try:
            import menu
            m = menu.Menu()
            if not m.tabs:
                m.set_defaults()
            m.save()
        except Exception:  # noqa: BLE001
            pass


def open_window(start_step=0):
    path = xbmcaddon.Addon("skin.master.work").getAddonInfo("path")
    step_idx = start_step
    while True:
        _DEFERRED["fn"] = None
        window = Setup("MasterWork_Setup.xml", path, "Default", "xml", initial_step=step_idx)
        try:
            window.doModal()
        finally:
            window.closing = True
            del window
        fn = _DEFERRED["fn"]
        if fn is None:
            break
        step_idx = _DEFERRED["step"]
        xbmc.sleep(150)
        try:
            fn()
        except Exception as error:  # noqa: BLE001
            log(f"deferred action: {error}")
        # Wait while any spawned RunScript dialog is open before reopening Setup
        mon = xbmc.Monitor()
        xbmc.sleep(600)
        for _ in range(120):
            if not cond("System.HasActiveModalDialog | Window.IsVisible(selectdialog) | Window.IsVisible(virtualkeyboard) | Window.IsVisible(filebrowser)") or mon.waitForAbort(0.25):
                break
    direct.clear()
    if RELOAD["skin"]:
        pbg = xbmcgui.DialogProgressBG()
        pbg.create("MasterWork", t("Applying settings and refreshing widgets...", "Instellingen toepassen en widgets vernieuwen..."))
        try:
            pbg.update(35, "MasterWork", t("Syncing theme colors...", "Themakleuren synchroniseren..."))
            run("RunScript(special://skin/scripts/settings.py,sync)")
            xbmc.sleep(400)
            pbg.update(75, "MasterWork", t("Reloading skin...", "Skin opnieuw laden..."))
            run("ReloadSkin()")
            xbmc.sleep(600)
            pbg.update(100, "MasterWork", t("Ready", "Klaar"))
        finally:
            pbg.close()


if __name__ == "__main__":
    first = len(sys.argv) > 1 and sys.argv[1] == "first"
    if first:
        home = xbmcgui.Window(10000)
        if xbmc.getInfoLabel(f"Skin.String({DONE})") or home.getProperty("masterwork.setup.shown"):
            sys.exit()
        home.setProperty("masterwork.setup.shown", "1")          # once per Kodi start, even when closed with Back
    if first:
        apply_default_preset()
    open_window()
