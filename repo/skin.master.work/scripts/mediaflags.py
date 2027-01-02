"""MasterWork: media flags in the lists with the big picture (issue #9; Settings > MasterWork > Media flags in the lists).

The title under the cursor gets the same flags as the player (4K, Dolby Vision, HEVC, Atmos, 7.1 ...) under its scores,
plus small labels with the languages of the sound and the subtitles. Films and episodes: what Kodi knows of the file.
A series or season: MasterWork asks the library for its episodes and shows the quality most of them have, with "mostly"
when they are not all the same.
The helper calls tick() several times a second. Fills Window(home).Property(masterwork.mf.*):
  img1..img6  flag images in player order     alang / slang  languages (EN · NL)
  t1..t7 / c1..c7 / k1..k7  the same flags as coloured text badges (text, badge colour, text colour), always sharp
  l1..l7 / w1..w7  the white logo of a flag (media/flaglogos) and its width class s/m/l/x; empty = the text badge
  most        '1' when it is what most episodes have          for  the title the flags belong to
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import json
import re
import time
from collections import Counter

import badges
import xbmc
import xbmcgui

HOME = xbmcgui.Window(10000)
OFF = "Skin.HasSetting(masterwork.mf.off)"
P = "masterwork.mf."
SLOTS = 8
PROPS = tuple(f"{k}{i}" for k in ("img", "t", "c", "k", "l", "w") for i in range(1, SLOTS + 1)) + ("alang", "slang", "most", "for", "strip", "bitdepth", "colorspace")
STATE = {"id": "", "since": 0.0, "done": ""}
SHOW_CACHE = {}                                   # 'tvshow:12' / 'season:12:3' -> flags, for this session

RES = [("8k", "8K", "8k"), ("4k", "4K", "4k"), ("1080", "1080p", "1080"), ("720", "720p", "720"), ("sd", "SD", "sd")]
HDR = {"dolbyvision": ("DV", "dolbyvision"), "hdr10plus": ("HDR10+", "hdr10plus"), "hdr10": ("HDR10", "hdr10"), "hlg": ("HLG", "hlg")}
VCODEC = {"hevc": ("HEVC", "hevc"), "h265": ("HEVC", "hevc"), "av1": ("AV1", "av1"), "h264": ("AVC", "h264"), "avc1": ("AVC", "h264"),
          "vp9": ("VP9", "vp9")}
CH = {8: ("7.1", "71"), 7: ("6.1", "61"), 6: ("5.1", "51"), 2: ("2.0", "20"), 1: ("1.0", "10")}


# key -> (badge text, badge colour, text colour): the coloured badges in the lists (look C, issue #9)
DARK, GREY, LIGHT, WHITE, BLACK = "FF3A3A3A", "FF555555", "FFD9D9D9", "FFFFFFFF", "FF111111"
BADGE = {"8k": ("8K", LIGHT, BLACK), "4k": ("4K", LIGHT, BLACK), "1080": ("1080P", DARK, WHITE), "720": ("720P", DARK, WHITE),
         "sd": ("SD", DARK, WHITE), "dolbyvision": ("DOLBY VISION", "FF7B35B0", WHITE), "hdr10plus": ("HDR10+", "FFC9A227", BLACK),
         "hdr10": ("HDR10", "FFC9A227", BLACK), "hlg": ("HLG", "FF2E8B57", WHITE), "hevc": ("HEVC", DARK, WHITE), "av1": ("AV1", DARK, WHITE),
         "h264": ("H.264", DARK, WHITE), "vp9": ("VP9", DARK, WHITE), "atmos": ("ATMOS", "FF262A33", WHITE),
         "dtsx": ("DTS:X", "FF2F6FD6", WHITE), "dtshd_ma": ("DTS-HD MA", "FF2F6FD6", WHITE), "dtshd_hra": ("DTS-HD HRA", "FF2F6FD6", WHITE),
         "dts": ("DTS", "FF2F6FD6", WHITE), "truehd": ("TRUEHD", "FF4A4A55", WHITE), "eac3": ("DD+", "FF4A4A55", WHITE),
         "ac3": ("DD", "FF4A4A55", WHITE), "aac": ("AAC", DARK, WHITE), "flac": ("FLAC", DARK, WHITE), "opus": ("OPUS", DARK, WHITE),
         "pcm": ("PCM", DARK, WHITE), "mp3": ("MP3", DARK, WHITE), "71": ("7.1", GREY, WHITE), "61": ("6.1", GREY, WHITE),
         "51": ("5.1", GREY, WHITE), "20": ("2.0", GREY, WHITE), "10": ("1.0", GREY, WHITE)}


# white logos in the lists (media/flaglogos, from the Bingie skin's flag set): key -> width class of its picture
LOGOS = {"10": "m", "1080": "s", "20": "m", "4k": "s", "51": "m", "61": "m", "71": "m", "720": "s", "8k": "s", "aac": "s",
         "ac3": "l", "atmos": "x", "bluray": "m", "dolbyvision": "l", "dts": "m", "dtshd_hra": "s", "dtshd_ma": "s", "dtsx": "l",
         "dvd": "l", "eac3": "l", "flac": "m", "h264": "l", "hdr10": "l", "hdtv": "s", "hevc": "x", "hlg": "l", "mp3": "m",
         "opus": "m", "pcm": "l", "truehd": "l", "vp9": "l", "web": "m"}
BADGE["dvdetail"] = ("", "FF5A2785", WHITE)      # 3.0.26: Dolby Vision profile (Kodi 22: ListItem.HdrDetail), text set in fill()
BADGE.update({"bluray": ("BLU-RAY", "FF1F5FBF", WHITE), "web": ("WEB", "FF2E8B57", WHITE), "hdtv": ("HDTV", "FF8A5A1F", WHITE),
              "dvd": ("DVD", GREY, WHITE)})
# the source in the file name (library files): Blu-ray (also remux), WEB, HDTV, DVD
SOURCES = [("bluray", r"remux|bdremux|blu-?ray|bdrip|brrip|bd25|bd50|bd66|bd100|uhd-?bd"),
           ("web", r"web-?dl|web-?rip|webrip|webdl|web|amzn|nf|dsnp|atvp|hmax|itunes"),
           ("hdtv", r"hdtv|pdtv|hdtvrip"),
           ("dvd", r"dvd|dvdrip|dvd5|dvd9|dvdr")]


def source(text):
    import re
    low = str(text or "").lower()
    for key, words in SOURCES:
        if re.search(rf"(?<![a-z0-9])(?:{words})(?![a-z0-9])", low):
            return key
    return ""


def cond(text):
    return xbmc.getCondVisibility(text)


def label(text):
    return xbmc.getInfoLabel(text)


def _img(name, key):
    """(picture, key): flags/<name>.png, or the flag the user chose for it (Settings > Player > flags), like the player does."""
    own = label(f"Skin.String(masterwork.flag.{key})")
    return own or f"flags/{name}.png", key


def res_tier(res, width=0):
    res = str(res or "").lower()
    if res in ("8k", "4320") or width >= 6000:
        return "8k"
    if res in ("4k", "2160") or width >= 3000:
        return "4k"
    if res == "1080" or width >= 1700:
        return "1080"
    if res == "720" or width >= 1100:
        return "720"
    if res in ("480", "540", "576", "sd") or width > 0:
        return "sd"
    return ""


def acodec_flag(codec):
    c = str(codec or "").lower()
    for start, name, key in (("dtshd_ma_x", "DTS-X", "dtsx"), ("truehd", "TRUEHD", "truehd"), ("dtshd_ma", "DTS-HDMA", "dtshd_ma"),
                             ("dtshd_hra", "DTS-HDHR", "dtshd_hra"), ("dts", "DTS", "dts"), ("eac3", "DD+", "eac3"), ("ac3", "DD", "ac3"),
                             ("aac", "AAC", "aac"), ("he_aac", "AAC", "aac"), ("flac", "FLAC", "flac"), ("opus", "OPUS", "opus"),
                             ("pcm", "PCM", "pcm"), ("mp3", "MP3", "mp3")):
        if c.startswith(start):
            return name, key
    return None


def audio_text(codec, channels):
    """3.0.29: 'truehd_atmos', '8' -> 'TRUEHD ATMOS 7.1' for the picture and sound line of the info page."""
    a = str(codec or "").lower()
    if not a:
        return ""
    af = acodec_flag(a)
    text = af[0] if af else a.upper().replace("_", " ")
    if ("atmos" in a) and "ATMOS" not in text:
        text += " ATMOS"
    try:
        ch = int(channels or 0)
    except ValueError:
        ch = 0
    layout = {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}.get(ch)
    return f"{text} {layout}" if layout else text


def dv_detail(detail):
    """Kodi 22 ListItem.HdrDetail of a Dolby Vision video ('7FEL', '7MEL', '8.1', '5') -> 'P7 FEL', 'P8.1', 'P5'."""
    d = str(detail or "").strip().upper()
    if not d:
        return ""
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([A-Z]+)?$", d)
    if not m:                                   # Kodi 21 does not know this infolabel: nothing
        return ""
    return f"P{m.group(1)}" + (f" {m.group(2)}" if m.group(2) else "")


def flags(res, hdr, vcodec, acodec, channels, hdrdetail=""):
    """The flag images in the player's order: resolution, HDR (+ Dolby Vision profile), video codec, Atmos, audio codec,
    channels."""
    out = []
    tier = res_tier(res)
    for t, name, key in RES:
        if t == tier:
            out.append(_img(name, key))
    if str(hdr or "").lower() in HDR:
        name, key = HDR[str(hdr).lower()]
        out.append(_img(name, key))
        if key == "dolbyvision" and dv_detail(hdrdetail):
            out.append(("", "dvdetail:" + dv_detail(hdrdetail)))
    if str(vcodec or "").lower() in VCODEC:
        name, key = VCODEC[str(vcodec).lower()]
        out.append(_img(name, key))
    a = str(acodec or "").lower()
    if a in ("truehd_atmos", "eac3_ddp_atmos") or "atmos" in a:
        out.append(_img("ATMOS", "atmos"))
    af = acodec_flag(a)
    if af:
        out.append(_img(*af))
    try:
        ch = int(channels or 0)
    except ValueError:
        ch = 0
    if ch in CH:
        out.append(_img(*CH[ch]))
    return out


def langs(text):
    """'eng / dut / eng' (Kodi 21) or 'en-GB / nl-NL' (Kodi 22) -> 'EN · NL' (each once, at most four)."""
    seen = []
    for part in str(text or "").replace(",", "/").split("/"):
        code = part.strip().lower()
        if not code or code in ("und", "unknown"):
            continue
        if "-" in code or "_" in code:            # Kodi 22 gives BCP 47 tags ('en-GB', 'pt-BR'): the language part
            code = re.split(r"[-_]", code)[0]
        short = xbmc.convertLanguage(code, xbmc.ISO_639_1) or code[:2]
        short = short.upper()
        if short not in seen:
            seen.append(short)
    return " · ".join(seen[:4])


def _rpc(method, params):
    res = json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))
    return res.get("result") or {}


# ---------------------------------------------------------------------------
# Bit Depth / Colour Space via ffprobe (cached)
# ---------------------------------------------------------------------------

_FFP_CACHE = {"path": "", "since": 0.0, "result": None}   # path -> probe dict
_BITDEPTH_MAP = {"8": "8-BIT", "10": "10-BIT", "12": "12-BIT", "16": "16-BIT"}
_COLORSPACE_MAP = {"bt2020": "BT.2020", "smpte2084": "BT.2020", "arib-std-b67": "BT.2020", "smpte432": "DCI-P3", "smpte431": "DCI-P3", "dcip3": "DCI-P3", "smpte240m": "SMPTE-C", "smpte170m": "BT.601", "bt470": "BT.601", "bt601": "BT.601", "fcc": "BT.601", "iec61966": "SRGB", "srgb": "SRGB", "gbr": "SRGB", "bt709": "BT.709"}


import shutil
HAS_FFPROBE = shutil.which("ffprobe") is not None

_FFP_CACHE = {"path": "", "since": 0.0, "result": None, "count": 0}  # path -> probe dict, max 64
_BITDEPTH_MAP = {"8": "8-BIT", "10": "10-BIT", "12": "12-BIT", "16": "16-BIT"}
_COLORSPACE_MAP = {"bt2020": "BT.2020", "smpte2084": "BT.2020", "arib-std-b67": "BT.2020", "smpte432": "DCI-P3", "smpte431": "DCI-P3", "dcip3": "DCI-P3", "smpte240m": "SMPTE-C", "smpte170m": "BT.601", "bt470": "BT.601", "bt601": "BT.601", "fcc": "BT.601", "iec61966": "SRGB", "srgb": "SRGB", "gbr": "SRGB", "bt709": "BT.709"}


def _evict_cache():
    """Evict oldest entries when cache exceeds 64 entries."""
    while _FFP_CACHE["count"] > 64:
        # Replace with oldest (circular buffer by key hash)
        _FFP_CACHE["path"] = ""
        _FFP_CACHE["result"] = None


def _ffprobe(path, duration=0):
    """Probe *path* using ffprobe with sampled frames.  Returns (data dict, (bitdepth_str, colorspace_str)) or ("", ("", ""))."""
    global _FFP_CACHE
    path = str(path or "").strip()
    if not path or path.startswith(("videodb://", "plugin://", "pvr://", "rtmp://", "smb://", "nfs://", "ftp://", "http://", "https://")):
        return (_FFP_CACHE["result"] or ""), (_FFP_CACHE.get("bd"), "") if _FFP_CACHE.get("bd") else ("", "")

    # Check cache
    if _FFP_CACHE["path"] == path and time.time() - _FFP_CACHE["since"] < 5.0:
        return _FFP_CACHE["result"] or "", (_FFP_CACHE.get("bd"), "") if _FFP_CACHE.get("bd") else ("", "")

    if not HAS_FFPROBE:
        _FFP_CACHE = {"path": path, "since": time.time(), "result": "", "bd": None, "count": _FFP_CACHE["count"]}
        return "", ("", "")

    try:
        import subprocess

        # Build interval string based on duration
        if duration > 900:
            pts = []
            pts.append("300%+0.2")
            pts.append("900%+0.2")
            if duration - 3600 > 10:
                pts.append("3600%+0.2")
            pts.append(f"max(0,{int(duration) - 600})%+0.2")
            intervals = ",".join(pts)
        elif duration > 15:
            mid = max(0, int(duration // 2) - 5)
            intervals = f"{mid}%+0.2,{mid + 10}%+0.2"
        else:
            intervals = "0%+0.5"

        cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-select_streams", "v:0",
            "-show_streams", "-show_frames",
            "-read_intervals", intervals,
            "-analyzeduration", "2000000", "-probesize", "2000000",
            path,
        ]
        out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=6).decode()
        data = json.loads(out)

        # Extract bitdepth & colorspace from stream + sampled frames
        bd, cs = _extract_from_probe(data)

        if _FFP_CACHE["count"] >= 64:
            _evict_cache()

        _FFP_CACHE = {"path": path, "since": time.time(), "result": data, "bd": bd, "cs": cs, "count": _FFP_CACHE["count"] + 1}
        return data, (bd, cs)
    except Exception:
        if _FFP_CACHE["count"] >= 64:
            _evict_cache()
        _FFP_CACHE = {"path": path, "since": time.time(), "result": "", "bd": None, "count": _FFP_CACHE["count"] + 1}
        return "", ("", "")


def _extract_from_probe(data):
    """Return (bitdepth_str, colorspace_str) from ffprobe stream + frame data."""
    bd = ""
    cs = ""

    streams = data.get("streams") or []
    frames = data.get("frames") or []

    # 1) Check stream-level metadata
    if streams:
        s = streams[0]
        bps = str(s.get("bits_per_raw_sample") or "").strip()
        if bps in _BITDEPTH_MAP:
            bd = _BITDEPTH_MAP[bps]
        if not bd:
            pix = str(s.get("pix_fmt") or "").lower()
            bd = _pix_fmt_to_bitdepth(pix)

        cp = str(s.get("color_primaries") or "").lower().strip()
        css = str(s.get("color_space") or "").lower().strip()
        cs = _cp_to_colorspace(cp, css)

    # 2) Check sampled frames (override if stream is empty)
    for f in frames:
        if not bd:
            bps = str(f.get("pix_fmt") or "").lower().strip()
            bd = _pix_fmt_to_bitdepth(bps)
        if not cs:
            cp = str(f.get("color_primaries") or "").lower().strip()
            css = str(f.get("color_space") or "").lower().strip()
            cs = _cp_to_colorspace(cp, css)

    return bd, cs


def _pix_fmt_to_bitdepth(pix):
    """Map pix_fmt to bit depth string, or ''."""
    if not pix:
        return ""
    for bits, lbl in ((16, "16-BIT"), (12, "12-BIT"), (10, "10-BIT")):
        if pix.endswith(f"{bits}le") or pix.endswith(f"{bits}be"):
            return lbl
    if pix.endswith(("8bit", "p8", "p10", "p12", "p16", "p20", "p24", "p30", "p36", "p42", "p48")):
        for bits, lbl in ((16, "16-BIT"), (12, "12-BIT"), (10, "10-BIT")):
            if f"p{bits}" in pix:
                return lbl
    # Default to 8-BIT for known 8-bit formats
    common_8bit = ("yuv420p", "yuv422p", "yuv444p", "yuv420p10", "yuv422p10", "yuv444p10",
                   "yuv444p16", "rgb24", "bgr24", "gbrp", "gbrp10le", "gbrp16le")
    if pix in common_8bit or any(pix.endswith(s) for s in ("420p", "422p", "444p")) and "10" not in pix and "12" not in pix and "16" not in pix:
        # Only if we haven't already found a bit-depth suffix
        if not any(pix.endswith(f"{b}le") or pix.endswith(f"{b}be") for b in (10, 12, 16)):
            return "8-BIT"
    return ""


def _cp_to_colorspace(cp, cs):
    """Map color_primaries and color_space to a colour-space string."""
    if not cp and not cs:
        return ""

    # color_primaries takes precedence
    if cp:
        if cp.startswith("smpte2085") or cp.startswith("smpte432") or cp.startswith("dcip3"):
            return "DCI-P3"
        if cp.startswith("bt2020") or cp == "2020":
            return "BT.2020"
        if cp == "smpte240m":
            return "SMPTE-C"
        if cp in ("smpte170m", "bt470bg", "bt470m"):
            return "BT.601"
        if cp.startswith("iec61966") or cp.startswith("srgb") or cp == "709":
            return "SRGB"
        if cp.startswith("bt709"):
            return "BT.709"
        return _COLORSPACE_MAP.get(cp, "")

    # Fall back to color_space
    if cs:
        if cs == "bt2020":
            return "BT.2020"
        if cs == "smpte240m":
            return "SMPTE-C"
        if cs in ("smpte170m", "bt470bg", "bt470m"):
            return "BT.601"
        if cs.startswith("bt709"):
            return "BT.709"
        if cs.startswith("smpte"):
            return "SMPTE-C"
        if cs.startswith("bt"):
            return "BT.709"

    return ""


def _get_stream(data, kind="video"):
    """Best video or audio stream dict from ffprobe result."""
    for s in (data.get("streams") or []):
        if s.get("codec_type") == kind:
            return s
    return {}


def bitdepth():
    """Return '8-BIT', '10-BIT', '12-BIT', '16-BIT', or ''."""
    path = label("ListItem.FileNameAndPath")
    dur_str = label("ListItem.Duration")
    try:
        duration = float(dur_str) * 60 if dur_str and dur_str.replace(".", "", 1).isdigit() else 0
    except (ValueError, TypeError):
        duration = 0
    data, (bd, _) = _ffprobe(path, duration)
    if bd:
        return bd
    # Final fallback: parse cached data stream-level
    if data:
        stream = _get_stream(data)
        bps = str(stream.get("bits_per_raw_sample") or "").strip()
        if bps in _BITDEPTH_MAP:
            return _BITDEPTH_MAP[bps]
        pix = str(stream.get("pix_fmt") or "").lower()
        bd = _pix_fmt_to_bitdepth(pix)
        if bd:
            return bd
    return ""


def colorspace():
    """Return 'BT.709', 'BT.2020', 'DCI-P3', 'SMPTE-C', 'SRGB', or ''."""
    path = label("ListItem.FileNameAndPath")
    dur_str = label("ListItem.Duration")
    try:
        duration = float(dur_str) * 60 if dur_str and dur_str.replace(".", "", 1).isdigit() else 0
    except (ValueError, TypeError):
        duration = 0
    data, (_, cs) = _ffprobe(path, duration)
    if cs:
        return cs
    # Final fallback: parse cached data stream-level
    if data:
        stream = _get_stream(data)
        cp = str(stream.get("color_primaries") or "").lower().strip()
        css = str(stream.get("color_space") or "").lower().strip()
        return _cp_to_colorspace(cp, css)
    return ""


def from_episodes(show_id, season=None):
    """(flags, mostly) for a series or one season: the quality most episodes have."""
    key = f"season:{show_id}:{season}" if season is not None else f"tvshow:{show_id}"
    if key in SHOW_CACHE:
        return SHOW_CACHE[key]
    params = {"tvshowid": int(show_id), "properties": ["streamdetails"]}
    if season is not None:
        params["season"] = int(season)
    episodes = _rpc("VideoLibrary.GetEpisodes", params).get("episodes") or []
    combos = Counter()
    for ep in episodes:
        sd = ep.get("streamdetails") or {}
        v = (sd.get("video") or [{}])[0] if sd.get("video") else {}
        a = (sd.get("audio") or [{}])[0] if sd.get("audio") else {}
        if not v:
            continue
        combos[(res_tier("", int(v.get("width") or 0)), str(v.get("hdrtype") or ""), str(v.get("codec") or ""),
                str(a.get("codec") or ""), int(a.get("channels") or 0))] += 1
    if not combos:
        SHOW_CACHE[key] = ([], False)
        return SHOW_CACHE[key]
    (tier, hdr, vcodec, acodec, ch), n = combos.most_common(1)[0]
    result = (flags(tier, hdr, vcodec, acodec, ch), n < sum(combos.values()))
    SHOW_CACHE[key] = result
    return result


def clear():
    if HOME.getProperty(P + "for"):
        for p in PROPS:
            HOME.clearProperty(P + p)


def fill(ident):
    dbtype = label("ListItem.DBType")
    most = False
    if dbtype in ("tvshow", "season"):
        show_id = label("ListItem.DBID") if dbtype == "tvshow" else (label("ListItem.TvShowDBID") or "")
        season = label("ListItem.Season") if dbtype == "season" else None
        if not show_id.isdigit() or (season is not None and not season.lstrip("-").isdigit()):
            imgs = []
        else:
            season_nr = int(season) if season is not None else None
            imgs, most = from_episodes(show_id, season_nr if season_nr is not None and season_nr >= 0 else None)
        alang = slang = ""
    else:
        imgs = flags(label("ListItem.VideoResolution"), label("ListItem.HdrType"), label("ListItem.VideoCodec"),
                     label("ListItem.AudioCodec"), label("ListItem.AudioChannels"), label("ListItem.HdrDetail"))
        found = source(label("ListItem.FileNameAndPath").rsplit("/", 1)[-1] + " " + label("ListItem.Label"))
        if found and imgs:
            imgs.insert(0, ("", found))
        alang, slang = langs(label("ListItem.AudioLanguage")), langs(label("ListItem.SubtitleLanguage"))
    for p in PROPS:
        HOME.clearProperty(P + p)
    if not imgs and not alang and not slang:
        return
    badges.show(P + "strip", [badges.FILES[key] for _img_, key in imgs[:SLOTS] if key in badges.FILES])
    for i, (img, key) in enumerate(imgs[:SLOTS], 1):
        HOME.setProperty(f"{P}img{i}", img)
        if key in LOGOS:
            HOME.setProperty(f"{P}l{i}", f"flaglogos/{key}.png")
            HOME.setProperty(f"{P}w{i}", LOGOS[key])
        if key.startswith("dvdetail:"):            # 3.0.26: 'P7 FEL' next to Dolby Vision (Kodi 22)
            key, detail = key.split(":", 1)
            text, colour, ink = detail, BADGE[key][1], BADGE[key][2]
        else:
            text, colour, ink = BADGE.get(key, (key.upper(), DARK, WHITE))
        HOME.setProperty(f"{P}t{i}", text)
        HOME.setProperty(f"{P}c{i}", colour)
        HOME.setProperty(f"{P}k{i}", ink)
    if alang:
        HOME.setProperty(P + "alang", alang)
    if slang:
        HOME.setProperty(P + "slang", slang)
    if most:
        HOME.setProperty(P + "most", "1")
    HOME.setProperty(P + "for", ident)
    bd = bitdepth()
    cs = colorspace()
    HOME.setProperty(P + "bitdepth", bd or "")
    HOME.setProperty(P + "colorspace", cs or "")


# 3.0.28: the scores of the info page as rings that fill up (Skin settings > Lists and info page > Details page)
RINGS = (("imdb", "IMDb", "FFF5C518", 10), ("tmdb", "TMDb", "FF01B4E4", 10), ("trakt", "Trakt", "FFED2224", 10),
         ("rt", "RT", "FFFA320A", 100), ("rta", "Popcorn", "FFF7B500", 100), ("mc", "MC", "FF66CC33", 100),
         ("mcu", "MC users", "FF66CC33", 10), ("lb", "Letterboxd", "FF00E054", 5))
MAX_RINGS = 6


def _number(text):
    m = re.search(r"\d+(?:[.,]\d+)?", str(text or ""))
    return float(m.group(0).replace(",", ".")) if m else None


def rings(shown):
    """Fill masterwork.ring.N.{v,s,c,n,l} (value as shown, ring step 5-100, colour, name, logo) for the scores of this title."""
    out = []
    if shown and cond("Skin.HasSetting(masterwork.scores.rings) + !Skin.HasSetting(masterwork.info.hideratings)"):
        for key, name, colour, scale in RINGS:
            if cond(f"Skin.HasSetting(masterwork.rate.hide.{key})"):
                continue
            if key in ("tmdb", "trakt"):
                value = label(f"ListItem.Rating({key})")
            elif key == "imdb":
                value = label("ListItem.Rating(imdb)") or HOME.getProperty("masterwork.omdb.imdb")
            else:
                value = HOME.getProperty(f"masterwork.omdb.{key}")
            number = _number(value)
            if not number:
                continue
            pct = max(0, min(100, number * 100 / scale))
            shown_value = f"{number:.1f}" if scale in (10, 5) and key not in ("tmdb", "trakt") else f"{round(pct)}"
            # 3.0.33: the logo of the site instead of its name, when you have the rating logos (Skin settings)
            logo_key = key
            if key in ("rt", "rta") and HOME.getProperty(f"masterwork.omdb.{key}c") == "FFE5484D":
                logo_key = "rt_rotten" if key == "rt" else "rta_spilt"
            logo = HOME.getProperty(f"masterwork.logo.{logo_key}") or HOME.getProperty(f"masterwork.logo.{key}")
            out.append((shown_value, str(max(5, int(round(pct / 5)) * 5)), colour, name, logo))
            if len(out) == MAX_RINGS:
                break
    for n in range(1, MAX_RINGS + 1):
        values = out[n - 1] if n <= len(out) else ("", "", "", "", "")
        for part, value in zip("vscnl", values):
            if HOME.getProperty(f"masterwork.ring.{n}.{part}") != value:
                HOME.setProperty(f"masterwork.ring.{n}.{part}", value)
    count = str(len(out)) if out else ""
    if HOME.getProperty("masterwork.ring.count") != count:
        HOME.setProperty("masterwork.ring.count", count)


def info_tick():
    """3.0.26: the audio languages and the Dolby Vision profile (Kodi 22) of the title on the info page (pills)."""
    shown = cond("Window.IsVisible(movieinformation)")
    rings(shown)
    for prop, text in (("info.alang", langs(label("ListItem.AudioLanguage")) if shown else ""),
                       ("info.audio", audio_text(label("ListItem.AudioCodec"), label("ListItem.AudioChannels")) if shown else ""),
                       ("info.dv", dv_detail(label("ListItem.HdrDetail")) if shown and label("ListItem.HdrType") == "dolbyvision" else "")):
        if HOME.getProperty(P + prop) != text:
            HOME.setProperty(P + prop, text)


def tick():
    info_tick()
    if cond(OFF) or not cond("Window.IsActive(videos) + [Container.Content(movies) | Container.Content(tvshows) | "
                             "Container.Content(seasons) | Container.Content(episodes)]"):
        STATE["id"] = STATE["done"] = ""
        clear()
        return
    ident = f"{label('ListItem.DBType')}:{label('ListItem.DBID')}:{label('ListItem.FileNameAndPath')}:{label('ListItem.Label')}"
    now = time.time()
    series = label("ListItem.DBType") in ("tvshow", "season")
    if ident != STATE["id"]:
        STATE["id"], STATE["since"], STATE["done"] = ident, now, ""
        if series:                                    # series and seasons ask the library: wait until the cursor rests
            clear()
            return
        STATE["done"] = ident                         # films and episodes: Kodi already knows their streams, show them at once
        fill(ident)
        return
    if STATE["done"] == ident or now - STATE["since"] < 0.3:
        return
    STATE["done"] = ident
    fill(ident)
