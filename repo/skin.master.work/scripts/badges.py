# -*- coding: utf-8 -*-
"""0.75.9: the quality badges follow the style chosen in AB Tools (Toggles > OSD Flags Style).

AB Tools keeps the choice in addon_data/plugin.program.abukarimtools/af3_flagstyle.json; the pictures are in
resource.images.af3.frbadges/<style>/ and resource.images.af3.classicflags/colorful/ (resolution, other, source, audio,
channels, aspectratio; the names are Kodi's own codec names). Window(home).Property(masterwork.badges) is then
  resource://<add-on>/<style>   the badges of that style      off   no badges      empty   the skin's own badges
"""
import hashlib
import json
import os
import re
import time

import xbmc
import xbmcgui
import xbmcvfs

HOME = xbmcgui.Window(10000)
PROP = "masterwork.badges"
TOOLS = "plugin.program.abukarimtools"
FR, CLASSIC = "resource.images.af3.frbadges", "resource.images.af3.classicflags"
STATE_FILE = xbmcvfs.translatePath(f"special://profile/addon_data/{TOOLS}/af3_flagstyle.json")
ADDONS = xbmcvfs.translatePath("special://home/addons/")
NEAREST = {"vincent": "metal", "aeonmq": "retro"}        # as AB Tools does when that set is not on the box (yet)
_last = {"t": 0.0}
_made = {}
CACHE = xbmcvfs.translatePath("special://profile/addon_data/skin.master.work/badges/")
HIGH, GAP = 110, 20

# the badge of a flag of mediaflags.py
FILES = {"8k": "resolution/8k", "4k": "resolution/4k", "1080": "resolution/1080", "720": "resolution/720", "sd": "resolution/480",
         "dolbyvision": "other/dolbyvision", "hdr10plus": "other/hdr10plus", "hdr10": "other/hdr10", "hlg": "other/hlg",
         "hevc": "source/hevc", "av1": "source/av1", "h264": "source/h264", "atmos": "audio/atmos", "dtsx": "audio/dtsx",
         "dtshd_ma": "audio/dtshd_ma", "dtshd_hra": "audio/dtshd_hra", "dts": "audio/dts", "truehd": "audio/truehd",
         "eac3": "audio/eac3", "ac3": "audio/ac3", "aac": "audio/aac", "flac": "audio/flac", "opus": "audio/opus",
         "pcm": "audio/pcm", "mp3": "audio/mp3", "71": "channels/8", "61": "channels/7", "51": "channels/6", "20": "channels/2",
         "10": "channels/1", "bluray": "other/bluray", "web": "other/web-dl", "hdtv": "other/hdtv", "dvd": "other/dvd"}


def enabled(addon):
    return xbmc.getCondVisibility(f"System.AddonIsEnabled({addon})")


def folder():
    """The value of the property for the choice in AB Tools."""
    if not enabled(TOOLS):
        return ""
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            style = str(json.load(fh).get("style") or "auto")
    except (OSError, ValueError, AttributeError):
        style = "auto"
    if style == "off":
        return "off"
    if style == "colorful":
        return f"resource://{CLASSIC}/colorful" if enabled(CLASSIC) else ""
    if style == "auto":
        style = "lucent"                                # Automatic: this skin has the Lucent look, so its badges
    if not re.match(r"^[a-z]+$", style) or not enabled(FR):
        return ""
    for name in (style, NEAREST.get(style, "")):
        if name and os.path.isdir(os.path.join(ADDONS, FR, "resources", name, "resolution")):
            return f"resource://{FR}/{name}"
    return ""


def tick(every=2.0):
    choice(every)
    items()


def choice(every):
    now = time.monotonic()
    if now - _last["t"] < every:
        return
    _last["t"] = now
    value = folder()
    if HOME.getProperty(PROP) != value:
        HOME.setProperty(PROP, value)
        xbmc.log(f"[skin.master.work] badges: {value or 'own badges'}", xbmc.LOGINFO)


def _local(path):
    """The file of a resource:// path of a badge."""
    addon, rest = path[len("resource://"):].split("/", 1)
    return os.path.join(ADDONS, addon, "resources", *rest.split("/"))


def strip(names):
    """One picture with these badges beside each other ('source/hevc', ...): Kodi cannot fit an image control to the width
    of its picture, so separate badges would stand far apart. Made once for each combination, then kept."""
    root = HOME.getProperty(PROP)
    if not root.startswith("resource://") or not names:
        return ""
    files = [f for f in (_local(f"{root}/{n}.png") for n in names) if os.path.isfile(f)]
    if not files:
        return ""
    stamp = "|".join(f"{f}:{int(os.path.getmtime(f))}" for f in files)
    if stamp in _made:
        return _made[stamp]
    out = os.path.join(CACHE, hashlib.md5(stamp.encode()).hexdigest() + ".png")
    if not os.path.isfile(out):
        from PIL import Image
        pics = []
        for f in files:
            with Image.open(f) as im:
                im = im.convert("RGBA")
                pics.append(im if im.height == HIGH else im.resize((max(1, round(im.width * HIGH / im.height)), HIGH), Image.LANCZOS))
        row = Image.new("RGBA", (sum(p.width for p in pics) + GAP * (len(pics) - 1), HIGH), (0, 0, 0, 0))
        x = 0
        for pic in pics:
            row.paste(pic, (x, 0))
            x += pic.width + GAP
        os.makedirs(CACHE, exist_ok=True)
        old = os.listdir(CACHE)
        if len(old) > 400:                              # combinations of styles that are not used any more
            for name in old:
                os.remove(os.path.join(CACHE, name))
        row.save(out + ".tmp", "PNG")
        os.replace(out + ".tmp", out)
    _made[stamp] = out
    return out


def names_of(what):
    """The badges of 'ListItem' or 'VideoPlayer', in the order of the skin's own."""
    def get(name):
        return xbmc.getInfoLabel(f"{what}.{name}").strip().lower()
    res, hdr, video, audio, chans, aspect = (get(n) for n in ("VideoResolution", "HdrType", "VideoCodec", "AudioCodec",
                                                             "AudioChannels", "VideoAspect"))
    if not (res or video or audio):
        return []
    out = [f"aspectratio/{aspect}" if aspect else "", f"resolution/{res}" if res else "",
           f"other/{hdr}" if hdr else ("other/sdr" if res else ""), f"source/{video}" if video else "",
           f"audio/{audio}" if audio else "", f"channels/{chans}" if chans else ""]
    return [n for n in out if n and ".." not in n]


def show(prop, names):
    try:
        value = strip(names)
    except Exception as error:  # noqa: BLE001 - no PIL or a broken picture: no badges, the rest goes on
        value = ""
        if not _last.get("error"):
            _last["error"] = True
            xbmc.log(f"[skin.master.work] badges: {error}", xbmc.LOGWARNING)
    if HOME.getProperty(prop) != value:
        HOME.setProperty(prop, value)


def items():
    """The strips of the title under the cursor (lists and info page) and of the video that plays."""
    if not HOME.getProperty(PROP).startswith("resource://"):
        return
    if xbmc.getCondVisibility("Window.IsActive(videos) | Window.IsActive(movieinformation)"):
        show("masterwork.badges.item", names_of("ListItem"))
    if xbmc.getCondVisibility("Player.HasVideo"):
        show("masterwork.badges.player", names_of("VideoPlayer"))
