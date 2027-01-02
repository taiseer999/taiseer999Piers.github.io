# -*- coding: utf-8 -*-
"""MasterWork 0.77.0: accounts manager - every account and key of MasterWork and TMDb Helper in one place.

    RunScript(special://skin/scripts/accounts.py)          the manager (Skin settings > Accounts, and the setup assistant)
    RunScript(special://skin/scripts/accounts.py,phone)    straight to the page for the phone

A key both of them use (OMDb, MDBList) is asked for once and written to both. Since 6.22 TMDb Helper keeps Trakt, MDBList,
TVDb and Gemini in modules of their own (script.module.tmdbhelper.sync.*): the key goes to the module; one that is not
installed yet gets its settings file first and is then offered for installation. A key is checked before it is saved: one
the service refuses is not saved, one that cannot be checked now (no network) is.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import concurrent.futures
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import xbmc
from arabic import ar
import xbmcaddon
import xbmcgui
import xbmcvfs

import info
import omdb
import phone
import tmdbaccount
import traktlogin

NL = xbmc.getLanguage(xbmc.ISO_639_1) == "nl"
HELPER = "plugin.video.themoviedb.helper"
MODULE = "script.module.tmdbhelper.sync."
OK, BAD, UNKNOWN = True, False, None
CHANGED = {"helper": False, "install": []}


def t(en, nl):
    return nl if NL else ar(en)


def log(text):
    xbmc.log(f"[skin.master.work] accounts: {text}", xbmc.LOGINFO)


def has(addon_id):
    return xbmc.getCondVisibility(f"System.HasAddon({addon_id})") and xbmc.getCondVisibility(f"System.AddonIsEnabled({addon_id})")


# ----------------------------------------------------------------------------- where a key is kept
class SkinKey:
    """A key file of MasterWork itself."""
    name = "MasterWork"

    def __init__(self, path):
        self.path = path

    def here(self):
        return True

    def get(self):
        return info._read_key(self.path)

    def set(self, value):
        xbmcvfs.mkdirs(omdb.DIR)
        if not value:
            xbmcvfs.delete(self.path)
            return not xbmcvfs.exists(self.path)
        with xbmcvfs.File(self.path, "w") as fh:
            fh.write(value)
        return self.get() == value


class AddonKey:
    """A setting of TMDb Helper, or of one of its modules."""
    name = "TMDb Helper"

    def __init__(self, addon_id, setting):
        self.addon_id, self.setting = addon_id, setting

    def here(self):
        return has(HELPER)

    def _file(self):
        return xbmcvfs.translatePath(f"special://profile/addon_data/{self.addon_id}/settings.xml")

    def _tree(self):
        try:
            return ET.parse(self._file()).getroot()
        except (OSError, ET.ParseError):
            return None

    def get(self):
        if has(self.addon_id):
            return xbmcaddon.Addon(self.addon_id).getSetting(self.setting).strip()
        root = self._tree()
        node = root.find(f"setting[@id='{self.setting}']") if root is not None else None
        return (node.text or "").strip() if node is not None else ""

    def set(self, value):
        if has(self.addon_id):
            xbmcaddon.Addon(self.addon_id).setSetting(self.setting, value)
            CHANGED["helper"] = CHANGED["helper"] or self.setting == "omdb_apikey"
            return xbmcaddon.Addon(self.addon_id).getSetting(self.setting) == value
        root = self._tree()                             # not installed (yet): it reads this file when it is
        if root is None:
            root = ET.Element("settings", version="2")
        node = root.find(f"setting[@id='{self.setting}']")
        if node is None:
            node = ET.SubElement(root, "setting", id=self.setting)
        node.text = value
        node.attrib.pop("default", None)
        os.makedirs(os.path.dirname(self._file()), exist_ok=True)
        ET.ElementTree(root).write(self._file(), encoding="utf-8")
        if value and self.addon_id != HELPER and self.addon_id not in CHANGED["install"]:
            CHANGED["install"].append(self.addon_id)
        return True


# ----------------------------------------------------------------------------- is the key right?
def ask(url, headers=None, body=None):
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers=dict({"User-Agent": "Kodi-skin.master.work", "Accept": "application/json",
                                                   "Content-Type": "application/json"}, **(headers or {})))
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.read()


def check(service, key):
    """(OK | BAD | UNKNOWN, text)"""
    if re.search(r"[^\x21-\x7e]", key):
        return BAD, t("That is not a key: it has spaces or other characters in it.", "Dat is geen sleutel: er zitten spaties of andere tekens in.")
    if not service["test"]:
        if re.fullmatch(service["shape"], key):
            return UNKNOWN, t("Saved. This service has no way to check a key.", "Opgeslagen. Deze dienst kan een sleutel niet controleren.")
        return BAD, t("This does not look like a key of this service. Not saved.", "Dit lijkt geen sleutel van deze dienst. Niet opgeslagen.")
    try:
        service["test"](key)
        return OK, t("The key works. Saved.", "De sleutel werkt. Opgeslagen.")
    except urllib.error.HTTPError as error:
        if error.code in (400, 401, 403, 404):
            extra = " " + t("A new OMDb key works only after the link in their e-mail.", "Een nieuwe OMDb-sleutel werkt pas na de link in hun e-mail.") \
                if service["id"] == "omdb" else ""
            return BAD, t("The service refused this key. Not saved.", "De dienst weigert deze sleutel. Niet opgeslagen.") + extra
        why = str(error.code)
    except Exception as error:  # noqa: BLE001
        why = type(error).__name__
    log(f"{service['id']}: could not be checked ({why})")
    return UNKNOWN, t("Saved, but it could not be checked now.", "Opgeslagen, maar kon nu niet gecontroleerd worden.")


def _omdb(key):
    if omdb.ask("tt0185937", key).get("Response") != "True":
        raise urllib.error.HTTPError("", 401, "", None, None)


SERVICES = [
    {"id": "tmdb", "optional": True, "name": "TMDb", "icon": "icons/movies.png", "link": "https://www.themoviedb.org/settings/api",
     "why": ("Posters, cast and trailers. Optional: MasterWork and TMDb Helper have a key built in.",
             "Posters, acteurs en trailers. Mag: MasterWork en TMDb Helper hebben een ingebouwde sleutel."),
     "places": [SkinKey(info.TMDB_KEYFILES[0])],
     "test": lambda k: ask(f"https://api.themoviedb.org/3/configuration?api_key={urllib.parse.quote(k, safe='')}")},
    {"id": "omdb", "name": "OMDb", "icon": "icons/star.png", "link": "https://www.omdbapi.com/apikey.aspx",
     "why": ("Ratings of IMDb, Rotten Tomatoes and Metacritic.", "Scores van IMDb, Rotten Tomatoes en Metacritic."),
     "places": [SkinKey(omdb.KEYFILE), AddonKey(HELPER, "omdb_apikey")], "test": _omdb},
    {"id": "mdblist", "name": "MDBList", "icon": "icons/list.png", "link": "https://mdblist.com/preferences/",
     "why": ("Lists, watchlist and extra ratings (Letterboxd).", "Lijsten, kijklijst en extra scores (Letterboxd)."),
     "places": [SkinKey(omdb.MDB_KEYFILE), AddonKey(MODULE + "mdblist", "apikey")],
     "test": lambda k: ask(f"https://api.mdblist.com/user?apikey={urllib.parse.quote(k, safe='')}")},
    {"id": "tvdb", "optional": True, "name": "TVDb", "icon": "icons/tv.png", "link": "https://thetvdb.com/dashboard/account/apikey",
     "why": ("Lists and awards of TheTVDB. Optional: TMDb Helper has a key built in.",
             "Lijsten en prijzen van TheTVDB. Mag: TMDb Helper heeft een ingebouwde sleutel."),
     "places": [AddonKey(MODULE + "tvdb", "apikey")],
     "test": lambda k: ask("https://api4.thetvdb.com/v4/login", body={"apikey": k})},
    {"id": "gemini", "name": "Gemini", "icon": "icons/sparkle.png", "link": "https://aistudio.google.com/apikey",
     "why": ("Recommendations by AI in TMDb Helper.", "Aanbevelingen door AI in TMDb Helper."),
     "places": [AddonKey(MODULE + "gemini", "apikey")],
     "test": lambda k: ask("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", {"x-goog-api-key": k})},
    {"id": "fanart", "name": "Fanart.tv", "icon": "icons/pictures.png", "link": "https://fanart.tv/get-an-api-key/",
     "why": ("New artwork sooner. Your personal key.", "Nieuwe artwork eerder. Je persoonlijke sleutel."),
     "places": [AddonKey(HELPER, "fanarttv_clientkey")], "test": None, "shape": r"[0-9a-fA-F]{32}"},
    {"id": "rpdb", "name": "RatingPosterDB", "icon": "icons/library.png", "link": "https://ratingposterdb.com/api-key/",
     "why": ("Posters with the ratings on them.", "Posters met de scores erop."),
     "places": [AddonKey(HELPER, "ratingposterdb_apikey")],
     "test": lambda k: ask(f"https://api.ratingposterdb.com/{urllib.parse.quote(k, safe='')}/isValid")},
]
BY_ID = {s["id"]: s for s in SERVICES}


def places(service):
    return [p for p in service["places"] if p.here()]


def services():
    return [s for s in SERVICES if places(s)]


def dots(key):
    return "••••" + key[-4:] if len(key) > 8 else ("••••" if key else "")


def current(service):
    return next((k for k in (p.get() for p in places(service)) if k), "")


def store(service, key):
    done = all([p.set(key) for p in places(service)])
    log(f"{service['id']}: {'saved' if key else 'removed'} in {', '.join(p.name for p in places(service))}{'' if done else ' - FAILED'}")
    return done


def save(sent):
    """{id: key} -> {id: (ok, text)}: checked side by side, then saved."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        found = dict(zip(sent, pool.map(lambda sid: check(BY_ID[sid], sent[sid]), sent)))
    for sid, (state, _text) in found.items():
        if state is not BAD and not store(BY_ID[sid], sent[sid]):
            found[sid] = (BAD, t("The key could not be saved on the box.", "De sleutel kon niet worden opgeslagen."))
    return found


def share():
    """A key that only one of the two has goes to the other as well. Returns the names."""
    names = []
    for service in services():
        keys = [(p, p.get()) for p in places(service)]
        have = {k for _p, k in keys if k}
        if len(have) == 1 and any(not k for _p, k in keys):
            value = have.pop()
            if all([p.set(value) for p, k in keys if not k]):
                names.append(service["name"])
    return names


# ----------------------------------------------------------------------------- the phone
def by_phone(only=None):
    heading = t("Enter keys with your phone", "Sleutels invullen met je telefoon")
    ip = phone.lan_ip()
    if not ip:
        xbmcgui.Dialog().ok(heading, t("The box is not connected to your home network.", "De box is niet verbonden met je thuisnetwerk."))
        return
    wanted = [s for s in services() if only in (None, s["id"])]
    try:
        server = phone.KeyServer(ip, lambda: [(s["id"], s["name"], t(*s["why"]), s["link"], dots(current(s))) for s in wanted], save)
    except OSError as error:
        log(f"server: {error}")
        xbmcgui.Dialog().ok(heading, t("The page for the phone could not be started.", "De pagina voor de telefoon kon niet starten."))
        return
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.3}, daemon=True)
    thread.start()

    def work(window):
        def result(done):
            marks = {OK: "✓", BAD: "✗", UNKNOWN: "✓"}
            window.status("   ".join(f"{marks[ok]} {BY_ID[sid]['name']}" for sid, (ok, _text) in done.items()),
                          not any(ok is BAD for ok, _text in done.values()))
        server.on_result = result
        monitor = xbmc.Monitor()
        waited = 0
        while not window.closed.is_set() and waited < 900:          # 15 minutes, then the page is gone
            if monitor.waitForAbort(1):
                break
            waited += 1
        if not window.closed.is_set():
            window.finish()
    try:
        phone.show(heading, t("1. Connect the phone to the same network as this box.\n2. Scan the code with the camera.\n"
                              "3. Paste the keys and press Check and save.",
                              "1. Verbind de telefoon met hetzelfde netwerk als deze box.\n2. Scan de code met de camera.\n"
                              "3. Plak de sleutels en druk op Controleren en opslaan."),
                   server.url, note=t("The page works only while this window is open.", "De pagina werkt alleen zolang dit venster open is."),
                   status=t("Waiting for the phone…", "Wachten op de telefoon…"), work=work)
    finally:
        server.shutdown()
        server.server_close()


# ----------------------------------------------------------------------------- Trakt and TMDb: signing in
def trakt_state():
    own, shared = traktlogin.load().get("access_token"), traktlogin.shared()
    user = xbmc.getInfoLabel(f"Skin.String({traktlogin.USER})")
    if not own and not shared:
        return False, t("not signed in", "niet ingelogd")
    where = "MasterWork + TMDb Helper" if shared else "MasterWork"
    return True, f"{where}{'  ·  ' + user if user else ''}"


def wait_for(condition, seconds):
    monitor = xbmc.Monitor()
    for _ in range(seconds * 2):
        if condition():
            return True
        if monitor.waitForAbort(0.5):
            break
    return False


def install(addon_id):
    """Kodi asks by itself whether it may install it."""
    if not has(addon_id):
        xbmc.executebuiltin(f"InstallAddon({addon_id})", True)
        wait_for(lambda: has(addon_id), 20)
    return has(addon_id)


def trakt():
    if not has(HELPER):
        traktlogin.menu()
        return
    own, shared = traktlogin.load().get("access_token"), traktlogin.shared()
    module = MODULE + "trakt"
    rows = [(t("Sign in - for MasterWork and TMDb Helper", "Inloggen - voor MasterWork en TMDb Helper"), "in")]
    if shared:
        rows.append((t("Sign out of TMDb Helper", "Uitloggen bij TMDb Helper"), "out"))
    rows.append((t("Separate sign-in for MasterWork only", "Aparte login alleen voor MasterWork") if not own
                 else t("MasterWork's own sign-in", "De eigen login van MasterWork"), "own"))
    pick = xbmcgui.Dialog().select("Trakt", [r[0] for r in rows])
    if pick < 0:
        return
    if rows[pick][1] == "own":
        traktlogin.menu()
        return
    if not install(module):
        xbmcgui.Dialog().ok("Trakt", t("TMDb Helper's Trakt module is not installed.", "De Trakt-module van TMDb Helper is niet geïnstalleerd."))
        return
    before = shared.get("access_token")
    if rows[pick][1] == "out":
        xbmc.executebuiltin(f"RunScript({module},action=revoke)")
        follow(lambda: not traktlogin.shared())
        if not own:
            xbmc.executebuiltin(f"Skin.Reset({traktlogin.USER})")
        return
    xbmc.executebuiltin(f"RunScript({module},action=authenticate)")      # shows the code for trakt.tv/activate
    if follow(lambda: traktlogin.shared().get("access_token") not in (None, before)):
        traktlogin.show_shared_user()


def follow(done):
    """Wait for another script's dialogs: until done() or until they are closed."""
    monitor = xbmc.Monitor()
    quiet = 0
    for _ in range(1400):
        if done():
            return True
        quiet = 0 if xbmc.getCondVisibility("System.HasActiveModalDialog") else quiet + 1
        if quiet > 16 or monitor.waitForAbort(0.5):
            break
    return done()


def helper_token():
    if not has(HELPER):
        return ""
    raw = xbmcaddon.Addon(HELPER).getSetting("tmdb_user_token")
    return raw if raw not in ("", "{}", "null") else ""


def tmdb_state():
    parts = []
    user = tmdbaccount.load().get("user") if tmdbaccount.load().get("session") else ""
    if user:
        parts.append(f"MasterWork ({user})")
    if helper_token():
        parts.append("TMDb Helper")
    return bool(parts), " + ".join(parts) or t("not signed in", "niet ingelogd")


def tmdb():
    mine, helper = bool(tmdbaccount.load().get("session")), bool(helper_token())
    rows = [("MasterWork", mine, "skin")] + ([("TMDb Helper", helper, "helper")] if has(HELPER) else [])
    items = [xbmcgui.ListItem(name, t("signed in - OK signs out", "ingelogd - OK logt uit") if on
                              else t("sign in by scanning a code with the phone", "inloggen door een code te scannen met de telefoon"))
             for name, on, _w in rows]
    for item, (_n, on, _w) in zip(items, rows):
        item.setArt({"icon": "icons/check.png" if on else "icons/user.png"})
    pick = xbmcgui.Dialog().select(t("TMDb account - TMDb asks each app separately", "TMDb-account - TMDb vraagt het per app"), items, useDetails=True)
    if pick < 0:
        return
    if rows[pick][2] == "skin":
        if mine:
            tmdbaccount.logout(tmdbaccount.load())
        else:
            tmdbaccount.login()
        return
    xbmc.executebuiltin(f"RunScript({HELPER},{'revoke_tmdb' if helper else 'authenticate_tmdb'})")
    follow(lambda: bool(helper_token()) != helper)


# ----------------------------------------------------------------------------- the manager
def key_state(service):
    keys = [(p, p.get()) for p in places(service)]
    have = [(p, k) for p, k in keys if k]
    if not have:
        return False, t("no key", "geen sleutel") if not service.get("optional") \
            else t("no key (optional)", "geen sleutel (mag)")
    if len(have) < len(keys):
        return False, t("only in {0}", "alleen in {0}").format(have[0][0].name) + "  " + dots(have[0][1])
    if len({k for _p, k in have}) > 1:
        return True, "  ·  ".join(f"{p.name} {dots(k)}" for p, k in have)
    return True, " + ".join(p.name for p, _k in have) + "  " + dots(have[0][1])


def key_menu(service):
    dialog = xbmcgui.Dialog()
    while True:
        now = current(service)
        rows = [(t("Enter with the phone", "Invullen met de telefoon"), "phone"), (t("Type here", "Hier typen"), "type")]
        if now:
            rows += [(t("Check the key", "Sleutel controleren"), "check"), (t("Remove the key", "Sleutel verwijderen"), "remove")]
        pick = dialog.select(service["name"], [r[0] for r in rows])
        if pick < 0:
            return
        what = rows[pick][1]
        if what == "phone":
            by_phone(service["id"])
            return
        if what == "type":
            new = dialog.input(service["name"]).strip()
            if new:
                dialog.ok(service["name"], save({service["id"]: new})[service["id"]][1])
                return
        elif what == "check":
            state, _text = check(service, now)
            dialog.ok(service["name"], {OK: t("The key works.", "De sleutel werkt."),
                                        BAD: t("The service refused this key.", "De dienst weigert deze sleutel."),
                                        UNKNOWN: t("The key could not be checked now.", "De sleutel kon nu niet gecontroleerd worden.")}[state])
        elif dialog.yesno(service["name"], t("Remove this key from {0}?", "Deze sleutel verwijderen uit {0}?").format(
                " + ".join(p.name for p in places(service)))):
            store(service, "")
            return


def share_menu():
    names = share()
    xbmcgui.Dialog().ok(t("Share keys", "Sleutels delen"),
                        t("Now in both: {0}", "Nu in allebei: {0}").format(", ".join(names)) if names
                        else t("Nothing to share: no key is in only one of them.", "Niets te delen: geen sleutel staat in maar één van de twee."))


def manager():
    at = 0
    while True:
        rows = [(t("Enter keys with your phone", "Sleutels invullen met je telefoon"),
                 t("Scan a code and paste all keys on one page", "Scan een code en plak alle sleutels op één pagina"), "icons/remote.png", by_phone)]
        for name, state, action, icon in (("Trakt", trakt_state, trakt, "icons/trakt.png"),
                                          (t("TMDb account", "TMDb-account"), tmdb_state, tmdb, "icons/user.png")):
            on, text = state()
            rows.append((name, text, "icons/check.png" if on else icon, action))
        for service in services():
            on, text = key_state(service)
            rows.append((t("{0} key", "{0}-sleutel").format(service["name"]), text, "icons/check.png" if on else service["icon"],
                         lambda s=service: key_menu(s)))
        if has(HELPER):
            rows.append((t("Share keys", "Sleutels delen"),
                         t("Copy a key that only MasterWork or TMDb Helper has to the other one",
                           "Kopieer een sleutel die alleen MasterWork of TMDb Helper heeft naar de andere"), "icons/refresh.png", share_menu))
        items = []
        for label, text, icon, _a in rows:
            item = xbmcgui.ListItem(label, text)
            item.setArt({"icon": icon})
            items.append(item)
        at = xbmcgui.Dialog().select(t("Accounts manager", "Accountbeheer"), items, preselect=at, useDetails=True)
        if at < 0:
            return
        try:
            rows[at][3]()
        except Exception as error:  # noqa: BLE001
            log(f"{rows[at][0]}: {type(error).__name__}: {error}")
            xbmcgui.Dialog().ok(rows[at][0], t("Something went wrong: ", "Er ging iets mis: ") + type(error).__name__)
        settle()


def settle():
    """After a change: missing modules offered, a word about TMDb Helper's service, the skin's label."""
    while CHANGED["install"]:
        addon_id = CHANGED["install"].pop(0)
        if not install(addon_id):
            xbmcgui.Dialog().ok("TMDb Helper", t("The key is kept, but TMDb Helper uses it only once this module is installed: {0}",
                                                 "De sleutel is bewaard, maar TMDb Helper gebruikt hem pas als deze module is geïnstalleerd: {0}").format(addon_id))
    if CHANGED["helper"]:                               # its service read the OMDb key when it started
        CHANGED["helper"] = False
        info.notify(t("TMDb Helper uses the new key everywhere after Kodi restarts", "TMDb Helper gebruikt de nieuwe sleutel overal na een herstart van Kodi"))
    xbmc.executebuiltin(f'Skin.SetString(masterwork.omdb.state,"{omdb.state_label()}")')


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "phone":
        by_phone()
        settle()
    else:
        manager()
