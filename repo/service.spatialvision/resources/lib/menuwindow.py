"""The window "Menu du raccourci": which views the remote's shortcut key offers (modules.py), each on or off, and the corners of
their pictures, while the left
shows the menu as it comes over the video (quickmenu.py). Made as "Apparence de l'analyse" is (picturewindow.py)."""

import os
import zlib

import layoutwindow
import modules
import picturewindow
import quickmenu
import scopes
from words import language_of, many, sayer, words_path

MANY = (32977, 32978, 32979, 32980)  # of the views
UNDER = {"scene": 32618, "heat": 32619, "hdr": 32509, "wide": 32510, "tools": 32608, "board": 32620, "playback": 32666}
AROUND = {"scene": 32622, "heat": 32623}  # those of the sound once the binaural view is on
PIECES = 1 + 2 * (1 + len(modules.SECTIONS)) + 3 * (1 + len(modules.MODULES))  # what darkens the video, the sections, the lines between, the frame; each view, its name, its frame; one's own views as one more


def own_views(addon):
    """(what is written under one's own views in the menu, "" for « Mes vues », their picture, the one with square corners), as
    quickmenu.offer() has them; () without any there."""
    try:
        import viewpictures
        import views
        import xbmcvfs

        folder = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
        found = views.offered(views.load(folder))
        if not found:
            return ()
        last = next((view for view in found if view["id"] == addon.getSettingString("own_view")), found[0])
        return (last["name"] if len(found) == 1 else "", *viewpictures.there(folder, os.path.join(addon.getAddonInfo("path"), "resources", "media"), last))
    except Exception:  # noqa: BLE001 - not in Kodi
        return ()


class MenuChoice:
    """The views offered, being chosen: one of them at least; and whether the corners of their pictures are square."""

    def __init__(self, offered, binaural=False, square=False, kinds=(), own=()):
        """`binaural`: whether Kodi plays for headphones; `kinds`: {view: the kind chosen last in the menu}, `own`: own_views(), for the
        pictures alone."""
        self.own = own
        self.offered, self.binaural, self.square, self.kinds = modules.of(" ".join(offered)), binaural, square, dict(kinds)

    @classmethod
    def read(cls, addon):
        kinds = {name: modules.KINDS[name][0][addon.getSettingInt(key) == 1][0] for name, key in (("heat", "heat_objects"), ("board", "board_view"))}
        return cls(modules.of(addon.getSettingString("remote_menu")), addon.getSettingBool("binaural"), addon.getSettingBool("menu_square"), kinds, own_views(addon))

    def whole(self):
        """All the menu has, one's own views first."""
        return [modules.OWN] * bool(self.own) + self.offered

    def settings(self):
        return {"remote_menu": ("String", " ".join(self.offered)), "menu_square": ("Bool", self.square)}

    def rows(self):
        return list(modules.MODULES) + ["corners"]

    def step(self, row, way):
        if row == "corners":
            self.square = not self.square
            return
        found = [name for name in modules.MODULES if (name in self.offered) != (name == row)]
        self.offered = found or self.offered

    def options(self, row):
        return (False, True), self.square if row == "corners" else row in self.offered


class BackChoice:
    """« Fermeture rapide »: which of the views the selector has the key that goes back takes away; the others stay, and the key does
    what it does without them."""

    def __init__(self, menu, keeps=(), own=False):
        """`menu`: the MenuChoice, whose views they are; `own`: whether the selector has views of one's own."""
        self.menu, self.keeps, self.own = menu, modules.kept(" ".join(keeps)), own

    @classmethod
    def read(cls, addon, menu):
        return cls(menu, addon.getSettingString("back_keeps").split(), bool(menu.own))

    def settings(self):
        return {"back_keeps": ("String", " ".join(self.keeps))}

    def rows(self):
        return [modules.OWN] * self.own + self.menu.offered

    def step(self, row, way):
        self.keeps = [name for name in (modules.OWN,) + modules.MODULES if (name in self.keeps) != (name == row)]

    def options(self, row):
        return None if row == "list" else ((False, True), row not in self.keeps)


class _BackWords:
    def __init__(self, say):
        self.say = say

    def row(self, c, row):
        if row == "list":  # the one that opens the others: how many it closes
            rows = c.rows()
            return self.say(32974), many(self.say, len([name for name in rows if name not in c.keeps]), len(rows), MANY), self.say(32981), None
        closes = row not in c.keeps
        return self.say(modules.OWN_VIEWS if row == modules.OWN else modules.WORDS[row]), self.say(32438 if closes else 32546), self.say(32975 if closes else 32976), None


class _MenuWords:
    def __init__(self, say):
        self.say = say

    def row(self, c, row):
        if row == "list":  # the one that opens the others: how many are offered
            return self.say(32612), many(self.say, len(c.offered), len(modules.MODULES), MANY), self.say(32986), None
        if row == "corners":
            return self.say(32383), self.say(32384 + c.square), self.say(32625 + c.square), None
        under = c.binaural and AROUND.get(row) or UNDER[row]
        return self.say(modules.WORDS[row]), self.say(32438 if row in c.offered else 32546), self.say(under), None

    def ends(self, c):
        return None


class _Sample:
    """The menu over the made-up film: files(choice), as picturewindow.Sample has it. Its words are drawn as those of the
    picture's analysis are: smaller than any of Kodi's letters."""

    def __init__(self, media, say, folder):
        self._media, self._say, self._folder, self._made = media, say, folder, {}
        here = os.path.dirname(os.path.abspath(__file__))
        told = [os.stat(path) for path in (os.path.join(media, "picture.bin"), os.path.abspath(__file__),
                                           words_path(os.path.dirname(os.path.dirname(here)), language_of(say)))]
        self._stamp = "menu-%s-%08x-" % (language_of(say), zlib.crc32(repr([(each.st_size, each.st_mtime_ns) for each in told]).encode()))
        try:
            os.makedirs(folder, exist_ok=True)
            for name in os.listdir(folder):
                if name.startswith("menu-") and not name.startswith(self._stamp):  # another version's
                    os.remove(os.path.join(folder, name))
        except OSError:
            pass

    def measure(self):
        pass

    def clear(self):
        pass

    def _words(self, number, wide, title):
        path = self._made[number, title] = os.path.join(self._folder, "%s%d%s.png" % (self._stamp, number, "-title" * title))
        if not os.path.exists(path):
            sheet = scopes.Sheet(scopes.load(self._media), wide, 40, clear=True)
            if title:
                sheet.text(self._say(number).upper(), 2, 20, "r18", scopes.DIM)
            else:
                sheet.text(self._say(number), wide / 2, 20, "r22", scopes.INK, "center")
            with open(path, "wb") as file:
                file.write(sheet.png())
        return path

    def _named(self, name, most):
        """One's own view's name, no wider than that; None if there is no letter for some of it."""
        media = scopes.load(self._media)
        sheet, path = scopes.Sheet(media, quickmenu.TILE[0], 40, clear=True), os.path.join(self._folder, "%sown-%08x.png" % (self._stamp, zlib.crc32(repr((name, most)).encode())))
        if any(letter not in media.told["fonts"]["r22"]["glyphs"] for letter in name):
            return None
        if self._made.get(modules.OWN) != path:
            for file in os.listdir(self._folder):
                if file.startswith(self._stamp + "own-"):
                    os.remove(os.path.join(self._folder, file))
            shown = name
            while sheet.wide_of(shown, "r22") > most and name:
                name = name[:-1].rstrip()
                shown = name + "..."
            sheet.text(shown, quickmenu.TILE[0] / 2, 20, "r22", scopes.INK, "center")
            with open(path, "wb") as file:
                file.write(sheet.png())
            self._made[modules.OWN] = path
        return path

    def files(self, c, at=""):
        """`at`: the view its frame is on, the first one if it is not there."""
        if len(c.whole()) < 2:
            return []
        media, white = lambda name: os.path.join(self._media, name), picturewindow.WHITE_ALL
        q, (tiles, titles, lines, (wide, high), top) = quickmenu, quickmenu.places(c.whole())
        found = [(media("menu_shade.png"), (0, q.SHADE, 1920, 1080 - q.SHADE), white)]
        found += [(self._words(text, 300, True), (x, top - q.OVER - 20, 300, 40), white) for text, x in titles]
        found += [(media("white.png"), (line, top, 3, q.NAME + 14 - top), q.RULE) for line in lines]
        for name, x in tiles.items():
            own = c.own if name == modules.OWN else ()
            file = media(q.picture_of("panel", square=c.square) if own else q.picture_of(name, c.binaural, c.square, c.kinds.get(name, "")))
            found.append((own and own[1 + c.square] or file, (x, top, wide, high), white))
            words = own and own[0] and self._named(own[0], q.under(x, wide)[1]) or self._words(modules.SHORT.get(name, modules.OWN_VIEWS), q.TILE[0], False)
            found.append((words, (x + (wide - q.TILE[0]) / 2, q.NAME - 20, q.TILE[0], 40), white))
        x = tiles.get(at, next(iter(tiles.values())))
        found.append((media(q.picture_of("frame", square=c.square)), (x - q.FAR, top - q.FAR, wide + 2 * q.FAR, high + 2 * q.FAR), q.frame(layoutwindow.ACCENT)))
        return found


def parts(addon, say, media, profile):
    note = lambda c: say(32395 if len(c.whole()) > 1 else 32621)  # noqa: E731
    return (32612, MenuChoice.read(addon), _MenuWords(say), _Sample(media, say, profile),
            lambda plan: picturewindow.preview(plan, PIECES, note))


def window(addon, media=None, profile=None):
    return picturewindow.window(addon, media, profile, parts)


def run(addon):
    picturewindow.run(addon, parts)
