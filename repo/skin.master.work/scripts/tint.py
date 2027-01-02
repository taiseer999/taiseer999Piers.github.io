# -*- coding: utf-8 -*-
"""MasterWork: the background takes on the colour of the poster you are on.

Run by the MasterWork helper (helper.py, TintJob). When a poster has had the focus for a
moment it fetches a small version of it (TMDB w92 / fanart.tv preview), works out its main colour and sets
Window(home).Property(masterwork.tint.a / .b) as AARRGGBB. The skin draws a soft glow in that colour and fades
between the two slots, so the colour flows from one poster to the next.

Kodi's Python has no image library, so the colour is read straight from the JPEG: only the DC value (the
average) of every 8x8 block is decoded, which is enough for a colour and fast on any box.
"""
import masterwork_path  # noqa: F401 - first: our own modules before those of other add-ons
import colorsys
import json
import re
import io
import os
import struct
import threading
import time
import urllib.parse
import urllib.request

import blurbg
import PIL.Image as PILImage
import xbmc
import xbmcgui
import xbmcvfs

HOME = xbmcgui.Window(10000)
CACHE_FILE = "special://profile/addon_data/skin.master.work/tint_cache.json"
CACHE_MAX = 600
ALPHA = "A0"


def log(text):
    xbmc.log(f"[skin.master.work] tint: {text}", xbmc.LOGINFO)


# ----------------------------------------------------------------------------- JPEG: block averages only
class _Bits:
    def __init__(self, data, pos):
        self.d, self.p, self.acc, self.n = data, pos, 0, 0
        self.marker = None

    def _byte(self):
        if self.marker is not None:
            return 0
        b = self.d[self.p] if self.p < len(self.d) else 0xFF
        self.p += 1
        if b == 0xFF:
            nxt = self.d[self.p] if self.p < len(self.d) else 0xD9
            if nxt == 0:
                self.p += 1
            else:
                self.marker = nxt
                self.p -= 1
                return 0
        return b

    def bit(self):
        if self.n == 0:
            self.acc, self.n = self._byte(), 8
        self.n -= 1
        return (self.acc >> self.n) & 1

    def bits(self, k):
        v = 0
        for _ in range(k):
            v = (v << 1) | self.bit()
        return v

    def restart(self):
        """Skip to after the next RSTn marker."""
        self.n = 0
        self.marker = None
        while self.p < len(self.d) - 1:
            if self.d[self.p] == 0xFF and 0xD0 <= self.d[self.p + 1] <= 0xD7:
                self.p += 2
                return
            self.p += 1


def _huff(lengths, symbols):
    table, code, k = {}, 0, 0
    for size in range(1, 17):
        for _ in range(lengths[size - 1]):
            table[(size, code)] = symbols[k]
            k += 1
            code += 1
        code <<= 1
    return table


def _decode(bits, table):
    code = 0
    for size in range(1, 17):
        code = (code << 1) | bits.bit()
        sym = table.get((size, code))
        if sym is not None:
            return sym
    raise ValueError("bad huffman code")


def _extend(v, s):
    return v - (1 << s) + 1 if s and v < (1 << (s - 1)) else v


def block_colours(data):
    """List of (r, g, b) per 8x8 luma block (chroma taken from its MCU)."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    pos, qt, dc_t, ac_t, comps, frame = 2, {}, {}, {}, [], None
    restart = 0
    dc_vals = {}            # comp id -> {(bx, by): value}
    while pos < len(data) - 4:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        pos += 2
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xD9:
            break
        length = struct.unpack(">H", data[pos:pos + 2])[0]
        seg = data[pos + 2:pos + length]
        if marker == 0xDB:
            i = 0
            while i < len(seg):
                pq, tq = seg[i] >> 4, seg[i] & 15
                qt[tq] = seg[i + 1] if pq == 0 else struct.unpack(">H", seg[i + 1:i + 3])[0]
                i += 1 + (64 if pq == 0 else 128)
        elif marker == 0xC4:
            i = 0
            while i < len(seg):
                tc, th = seg[i] >> 4, seg[i] & 15
                lengths = list(seg[i + 1:i + 17])
                n = sum(lengths)
                table = _huff(lengths, list(seg[i + 17:i + 17 + n]))
                (dc_t if tc == 0 else ac_t)[th] = table
                i += 17 + n
        elif marker == 0xDD:
            restart = struct.unpack(">H", seg[:2])[0]
        elif marker in (0xC0, 0xC1, 0xC2):
            frame = "progressive" if marker == 0xC2 else "baseline"
            height, width = struct.unpack(">HH", seg[1:5])
            comps = []
            for c in range(seg[5]):
                cid, hv, tq = seg[6 + 3 * c], seg[7 + 3 * c], seg[8 + 3 * c]
                comps.append({"id": cid, "h": hv >> 4, "v": hv & 15, "tq": tq})
            hmax = max(c["h"] for c in comps)
            vmax = max(c["v"] for c in comps)
            mcux = (width + 8 * hmax - 1) // (8 * hmax)
            mcuy = (height + 8 * vmax - 1) // (8 * vmax)
            for c in comps:
                c["bw"] = (width * c["h"] // hmax + 7) // 8
                c["bh"] = (height * c["v"] // vmax + 7) // 8
                dc_vals[c["id"]] = {}
        elif marker in (0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            raise ValueError("unsupported JPEG")
        elif marker == 0xDA:
            ns = seg[0]
            scomps = []
            for k in range(ns):
                cid, t = seg[1 + 2 * k], seg[2 + 2 * k]
                comp = next(c for c in comps if c["id"] == cid)
                scomps.append((comp, t >> 4, t & 15))
            ss, se, ah_al = seg[1 + 2 * ns], seg[2 + 2 * ns], seg[3 + 2 * ns]
            ah, al = ah_al >> 4, ah_al & 15
            bits = _Bits(data, pos + length)
            if frame == "progressive" and not (ss == 0 and ah == 0):
                # refinement / AC scans: not needed; skip the entropy data
                pos = _skip_entropy(data, pos + length)
                continue
            pred = {c["id"]: 0 for c, _, _ in scomps}
            count = 0

            def unit(comp, dct, act, bx, by):
                s = _decode(bits, dc_t[dct])
                diff = _extend(bits.bits(s), s)
                pred[comp["id"]] += diff
                dc_vals[comp["id"]][(bx, by)] = pred[comp["id"]] << al if frame == "progressive" else pred[comp["id"]]
                if frame == "baseline":
                    k = 1
                    table = ac_t[act]
                    while k < 64:
                        rs = _decode(bits, table)
                        r, s2 = rs >> 4, rs & 15
                        if s2 == 0:
                            if r != 15:
                                break
                            k += 16
                            continue
                        k += r
                        bits.bits(s2)
                        k += 1

            def maybe_restart():
                nonlocal count
                if restart:
                    count += 1
                    if count % restart == 0:
                        bits.restart()
                        for key in pred:
                            pred[key] = 0

            if ns == 1:
                comp, dct, act = scomps[0]
                for by in range(comp["bh"]):
                    for bx in range(comp["bw"]):
                        unit(comp, dct, act, bx, by)
                        maybe_restart()
            else:
                for my in range(mcuy):
                    for mx in range(mcux):
                        for comp, dct, act in scomps:
                            for v in range(comp["v"]):
                                for h in range(comp["h"]):
                                    unit(comp, dct, act, mx * comp["h"] + h, my * comp["v"] + v)
                        maybe_restart()
            pos = _skip_entropy(data, bits.p)
            if all(dc_vals[c["id"]] for c in comps):
                break
            continue
        pos += length
    if not comps or not dc_vals[comps[0]["id"]]:
        raise ValueError("no image data")
    y = comps[0]
    hmax = max(c["h"] for c in comps)
    vmax = max(c["v"] for c in comps)
    out = []
    for (bx, by), dcy in dc_vals[y["id"]].items():
        Y = dcy * qt.get(y["tq"], 1) / 8 + 128
        if len(comps) >= 3:
            vals = []
            for c in comps[1:3]:
                cx = bx * c["h"] // hmax if y["h"] == hmax else bx
                cy = by * c["v"] // vmax if y["v"] == vmax else by
                vals.append(dc_vals[c["id"]].get((cx, cy), 0) * qt.get(c["tq"], 1) / 8)
            cb, cr = vals
        else:
            cb = cr = 0
        r = Y + 1.402 * cr
        g = Y - 0.344136 * cb - 0.714136 * cr
        b = Y + 1.772 * cb
        out.append(tuple(max(0, min(255, int(x))) for x in (r, g, b)))
    return out


def _skip_entropy(data, pos):
    """Position of the next real marker after entropy coded data."""
    while pos < len(data) - 1:
        if data[pos] == 0xFF and data[pos + 1] != 0 and not (0xD0 <= data[pos + 1] <= 0xD7):
            return pos
        pos += 1
    return pos


def main_colour(pixels):
    """The most striking colour: a hue histogram weighted by saturation, then made calm enough for a glow."""
    bins = {}
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if v < 0.12 or (s < 0.15 and v > 0.9):
            continue
        w = (s ** 1.5) * (0.4 + v)
        k = int(h * 18) % 18
        acc = bins.setdefault(k, [0.0, 0.0, 0.0, 0.0])
        acc[0] += r * w
        acc[1] += g * w
        acc[2] += b * w
        acc[3] += w
    if not bins:
        return None
    best = max(bins.values(), key=lambda a: a[3])
    if best[3] <= 0:
        return None
    r, g, b = (best[i] / best[3] / 255 for i in range(3))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    s = min(max(s, 0.35), 0.85)
    v = min(max(v, 0.55), 0.85)
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return "%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))


def two_colours(pixels):
    """Return 2 dark-faithful tint colours from fanart:
    - Very dark / near-black scenes return pure black ("000000", "000000").
    - Dark / moody scenes preserve their real dark brightness without neon boosting.
    """
    if not pixels:
        return ("000000", "000000")

    total_v = 0.0
    bins = {}
    for r, g, b in pixels:
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        total_v += v
        # Sample close-to-black pixels too (v >= 0.05), skipping only pure black & blown-out white
        if v < 0.05 or (s < 0.12 and v > 0.88):
            continue
        w = (s ** 1.35) * (0.25 + v)
        k = int(h * 18) % 18
        acc = bins.setdefault(k, [0.0, 0.0, 0.0, 0.0, 0.0])
        acc[0] += r * w
        acc[1] += g * w
        acc[2] += b * w
        acc[3] += w
        acc[4] += v * w

    avg_v = total_v / max(1, len(pixels))
    if not bins or avg_v < 0.055:
        return ("000000", "000000")

    ranked = sorted(bins.items(), key=lambda kv: kv[1][3], reverse=True)

    def bin_to_hex(k):
        acc = bins[k]
        if acc[3] <= 0:
            return "000000"
        r, g, b = (acc[i] / acc[3] / 255.0 for i in range(3))
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        mean_v = acc[4] / acc[3]
        # Keep dark fanart dark & moody instead of inflating dark brown/red into bright yellow!
        s = min(max(s, 0.25), 0.82)
        if mean_v < 0.25:
            v = min(max(mean_v * 1.45, 0.12), 0.36)
        else:
            v = min(max(v * 0.92, 0.24), 0.62)
        r, g, b = colorsys.hsv_to_rgb(h, s, v)
        return "%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))

    if len(ranked) < 2:
        k1 = ranked[0][0]
        c1 = bin_to_hex(k1)
        h1, s1, v1 = colorsys.rgb_to_hsv(
            int(c1[0:2], 16) / 255.0,
            int(c1[2:4], 16) / 255.0,
            int(c1[4:6], 16) / 255.0,
        )
        h2 = (h1 + 0.055) % 1.0
        r2, g2, b2 = colorsys.hsv_to_rgb(h2, min(s1 * 1.05, 0.82), max(0.08, v1 * 0.65))
        c2 = "%02X%02X%02X" % (int(r2 * 255), int(g2 * 255), int(b2 * 255))
        return c1, c2

    for i in range(len(ranked)):
        for j in range(i + 1, len(ranked)):
            k1, k2 = ranked[i][0], ranked[j][0]
            dist = min(abs(k1 - k2), 18 - abs(k1 - k2))
            if 2 <= dist <= 6:
                return bin_to_hex(k1), bin_to_hex(k2)
    for i in range(len(ranked)):
        for j in range(i + 1, len(ranked)):
            k1, k2 = ranked[i][0], ranked[j][0]
            dist = min(abs(k1 - k2), 18 - abs(k1 - k2))
            if dist >= 7:
                return bin_to_hex(k1), bin_to_hex(k2)

    k1, k2 = ranked[0][0], ranked[1][0]
    return bin_to_hex(k1), bin_to_hex(k2)


# ----------------------------------------------------------------------------- local poster fallback
def local_poster(art):
    """Read a local/special:// poster image and return 64×96 RGB pixels for colour analysis."""
    try:
        if not art:
            return None, None
        orig = art
        # Unquote BEFORE stripping trailing slash so any Kodi image:// poster URL resolves cleanly
        path = urllib.parse.unquote(art[8:]) if art.startswith("image://") else art
        path = xbmcvfs.translatePath(path.rstrip("/"))
        # Skip video file extensions – Kodi's video-frame path shouldn't reach here
        if os.path.splitext(path)[1].lower() in (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".m2ts", ".iso", ".wmv", ".webm"):
            return None, None
        raw = None
        if os.path.isfile(path):
            with open(path, "rb") as f:
                raw = f.read()
        if not raw:
            vf = xbmcvfs.File(orig, "r")
            raw = vf.readBytes()
            vf.close()
        img = PILImage.open(io.BytesIO(bytes(raw)))
        img.draft("RGB", (64, 96))
        img = img.convert("RGB").resize((64, 96), PILImage.BILINEAR)
        return two_colours(list(img.getdata()))
    except Exception as exc:
        log(f"local_poster error for {path[:80]}: {exc}")
        return None, None


# ----------------------------------------------------------------------------- where to get a small picture
def small_url(art):
    if not art:
        return ""
    if art.startswith("image://"):
        art = urllib.parse.unquote(art[8:].rstrip("/"))
    m = re.match(r"(https?://image\.tmdb\.org/t/p/)[^/]+(/.+)$", art)
    if m:
        return f"{m.group(1)}w92{m.group(2)}"
    if "assets.fanart.tv/fanart/" in art:
        return art.replace("/fanart/", "/preview/")
    return ""


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Kodi skin.master.work"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        return resp.read(400000)


class Cache:
    def __init__(self):
        self.data = {}
        try:
            with xbmcvfs.File(CACHE_FILE) as fh:
                self.data = json.loads(fh.read() or "{}")
        except Exception:  # noqa: BLE001
            self.data = {}
        # Purge stale grey cache entries (old complementary fallback).
        self.data = {
            k: v
            for k, v in self.data.items()
            if "A8BCD0|687C90" not in v
        }
        self.dirty = 0

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value
        self.dirty += 1
        if len(self.data) > CACHE_MAX:
            for k in list(self.data)[: len(self.data) - CACHE_MAX]:
                del self.data[k]
        if self.dirty >= 3:
            self.save()

    def save(self):
        if not self.dirty:
            return
        try:
            xbmcvfs.mkdirs("special://profile/addon_data/skin.master.work/")
            with xbmcvfs.File(CACHE_FILE, "w") as fh:
                fh.write(json.dumps(self.data))
            self.dirty = 0
        except Exception:  # noqa: BLE001
            pass


def colour_for(art, cache):
    url = small_url(art)
    key = url or art
    hit = cache.get(key)
    if hit is not None and "|" in hit:
        parts = hit.split("|")
        if len(parts) == 2:
            # Both empty → cached failure ("|"). Let it recompute to overwrite.
            if not parts[0] and not parts[1]:
                pass  # fall through to recompute local_poster / fetch
            else:
                return (parts[0] or None) or None, (parts[1] or None) or None
        else:
            return None, None
    if url:
        try:
            raw = fetch(url)
        except Exception as error:  # noqa: BLE001 - offline or slow: not remembered, tried again next time
            log(f"{url}: {error}")
            return None, None
        try:
            colours = two_colours(block_colours(raw))
        except Exception:  # noqa: BLE001 - a picture that cannot be read: remembered as "no colour"
            colours = None, None
    else:
        colours = local_poster(art)
    cache.put(key, (colours[0] or "") + "|" + (colours[1] or ""))
    log(f"resolved: art={art}, c1={colours[0]}, c2={colours[1]}")
    return colours



_tint_lock = threading.Lock()
_tint_event = threading.Event()
_tint_target = {"art": "", "cache": None, "state": None}
_tint_thread = None


def _tint_worker():
    while True:
        _tint_event.wait()
        _tint_event.clear()
        with _tint_lock:
            art = _tint_target["art"]
            cache = _tint_target["cache"]
            state = _tint_target["state"]
        if not art or cache is None or state is None:
            continue
        colour = colour_for(art, cache)
        # Apply immediately if the user is still focused on this exact item's art
        if state.get("art") == art:
            state["done"] = art
            if colour:
                set_colour(colour, state)


def _queue_tint(art, cache, state):
    global _tint_thread
    with _tint_lock:
        _tint_target["art"] = art
        _tint_target["cache"] = cache
        _tint_target["state"] = state
    if _tint_thread is None or not _tint_thread.is_alive():
        _tint_thread = threading.Thread(target=_tint_worker, daemon=True, name="masterwork-tint")
        _tint_thread.start()
    _tint_event.set()


# ----------------------------------------------------------------------------- the service
ACTIVE = "Window.IsActive(home) | Window.IsActive(videos) | Window.IsActive(movieinformation)"


_SKIPPED = {"last": ""}


def _try_art(name, first, _VIDEO_EXTS):
    """Try one art label. Updates `first` via nonlocal and returns (first, result|None)."""
    art = xbmc.getInfoLabel(name)
    if art:
        decoded = urllib.parse.unquote(art).rstrip("/")
        if os.path.splitext(decoded)[1].lower() not in _VIDEO_EXTS:
            first = first or art
            if small_url(art):
                return first, art
    return first, None


def _try_fanart(name, first):
    """Try one fanart label. Returns (first, result|None)."""
    art = xbmc.getInfoLabel(name)
    if art:
        first = first or art
        return first, art
    return first, None


def _query_containers(cid_list, art_types, first, _VIDEO_EXTS):
    """Try art labels for a list of container IDs. Returns (first, result|None)."""
    for _cid in cid_list:
        for _at in art_types:
            _n = f"Container({_cid}).ListItem.Art({_at})"
            _v = _try_art(_n, first, _VIDEO_EXTS)
            if _v:
                first, ret = _v
            # Always keep the latest `first` even when ret is None,
            # so local/cached image:// paths survive across calls.
            if ret is not None:
                return first, ret
    return first, None


def _is_landscape_row(row_id):
    """Return True if *row_id* refers to a landscape-style row.

    Checked dynamically (any condition true → landscape):
      1. Skin string *masterwork.w{slot}.style* == "landscape"
      2. row_id prefix is 82xx / 84xx (hard-coded legacy)
      3. Container DBType is "episode"
    """
    # 1. Skin-string style check — derive slot from row_id.
    try:
        slot = int(row_id) % 100
    except (ValueError, TypeError):
        slot = None
    if slot is not None:
        style = xbmc.getInfoLabel(f"Skin.String(masterwork.w{slot}.style)")
        if style == "landscape":
            return True
    # 2. Legacy prefix check.
    if row_id.startswith(("82", "84")):
        return True
    # 3. Episode DBType check.
    db_type = xbmc.getInfoLabel(f"Container({row_id}).ListItem.DBType")
    if db_type == "episode":
        return True
    return False


def focused_art():
    _VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".m2ts", ".iso", ".wmv", ".webm")
    _IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
    first = ""

    # Art sampling order per container group.
    _EPISODE_LANDSCAPE = (
        "thumb", "landscape", "fanart", "discart", "banner", "clearart",
        "clearlogo", "stamp", "icon",
    )
    _LANDSCAPE = (
        "fanart", "tvshow.fanart", "landscape", "tvshow.landscape", "thumb", "poster", "tvshow.poster",
    )
    _POSTER = (
        "fanart", "tvshow.fanart", "landscape", "tvshow.landscape",
        "poster", "tvshow.poster", "season.poster", "thumb",
    )

    # ------------------------------------------------------------------ Home window
    if xbmc.getCondVisibility("Window.IsActive(home)"):
        row_id = HOME.getProperty("masterwork.row") or ""
        # Direct query: try the exact row container first.
        if row_id.isdigit():
            _order = _LANDSCAPE if _is_landscape_row(row_id) else _POSTER
            first, _ret = _query_containers((int(row_id),), _order, first, _VIDEO_EXTS)
            if _ret or first:
                return _ret or first
        # Dynamic landscape detection → use landscape art priority.
        if _is_landscape_row(row_id):
            _landscape_row_ids = tuple(range(8201, 8216)) + tuple(range(8401, 8411))
            for _cid in _landscape_row_ids:
                _v = _query_containers((_cid,), _LANDSCAPE, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]
            # Fallback: try general poster containers in poster order.
            for _cid in range(50, 88):
                _v = _query_containers((_cid,), _POSTER, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]
            # Fallback: episode containers.
            for _cid in (5601, 593):
                _v = _query_containers((_cid,), _EPISODE_LANDSCAPE, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]
        else:
            # Non-landscape (poster) rows: sample poster order.
            _poster_row_ids = tuple(range(8101, 8116)) + tuple(range(8301, 8311)) + (8091,)
            for _cid in _poster_row_ids:
                _v = _query_containers((_cid,), _POSTER, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]
            # Fallback: poster showcase containers.
            for _cid in (591, 592, 594, 595):
                _v = _query_containers((_cid,), _POSTER, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]
            # Fallback: general poster containers.
            for _cid in range(50, 88):
                _v = _query_containers((_cid,), _POSTER, first, _VIDEO_EXTS)
                if _v[1] is not None:
                    return _v[1]

    # ------------------------------------------------------------------ Videos / MovieInfo
    if xbmc.getCondVisibility("Window.IsActive(movieinformation)"):
        for _art_expr in ("ListItem.Art(poster)", "ListItem.Art(tvshow.poster)", "ListItem.Art(fanart)", "ListItem.Art(tvshow.fanart)"):
            _val = xbmc.getInfoLabel(_art_expr)
            if _val:
                return _val

    _VIDEO_WINDOWS = "Window.IsActive(videos)"
    if xbmc.getCondVisibility(_VIDEO_WINDOWS):
        # Landscape containers (display $VAR[ItemLandscape] / $VAR[MasterWorkEpThumb]).
        _landscape_cids = (53, 55, 57, 74, 76, 77, 78, 79, 80, 5601, 593)
        for _cid in _landscape_cids:
            if not xbmc.getCondVisibility(f"Control.IsVisible({_cid})"):
                continue
            _v = _query_containers((_cid,), _LANDSCAPE, first, _VIDEO_EXTS)
            if _v[1] is not None:
                return _v[1]
        # Poster containers.
        _poster_cids = (50, 51, 52, 54, 70, 71, 72, 73, 75,
                        81, 82, 83, 84, 85, 86, 87,
                        591, 592, 594, 595)
        for _cid in _poster_cids:
            if not xbmc.getCondVisibility(f"Control.IsVisible({_cid})"):
                continue
            _v = _query_containers((_cid,), _POSTER, first, _VIDEO_EXTS)
            if _v[1] is not None:
                return _v[1]

    # ------------------------------------------------------------------ Fallback: blind scan
    # Episode containers: 5601 (SeriesPage episode row), 593 (TwoPaneList).
    for _cid in (5601, 593):
        for _at in _EPISODE_LANDSCAPE:
            _n = f"Container({_cid}).ListItem.Art({_at})"
            _v = _try_art(_n, first, _VIDEO_EXTS)
            if _v:
                first, ret = _v
                if ret is not None:
                    return ret

    # Poster showcase containers: 591, 592, 594, 595.
    for _cid in (591, 592, 594, 595):
        for _at in _POSTER:
            _n = f"Container({_cid}).ListItem.Art({_at})"
            _v = _try_art(_n, first, _VIDEO_EXTS)
            if _v:
                first, ret = _v
                if ret is not None:
                    return ret

    # General poster containers: 50-87.
    for _cid in range(50, 88):
        for _at in _POSTER:
            _n = f"Container({_cid}).ListItem.Art({_at})"
            _v = _try_art(_n, first, _VIDEO_EXTS)
            if _v:
                first, ret = _v
                if ret is not None:
                    return ret

    # Fallback: current container / focused item (no explicit container ID).
    for _at in ("poster", "tvshow.poster", "season.poster",
                "thumb", "landscape", "fanart"):
        for _prefix in ("Container.ListItem.Art", "ListItem.Art"):
            _n = f"{_prefix}({_at})"
            _v = _try_art(_n, first, _VIDEO_EXTS)
            if _v:
                first, ret = _v
                if ret is not None:
                    return ret

    # Fallback: scan FolderPath for *-poster.* or poster*.* images
    if not first:
        for folder_key in ("Container.ListItem.FolderPath", "ListItem.FolderPath"):
            folder = xbmcvfs.translatePath(xbmc.getInfoLabel(folder_key))
            if folder and os.path.isdir(folder):
                try:
                    for fname in os.listdir(folder):
                        lower = fname.lower()
                        if lower.startswith("poster") or "-poster." in lower:
                            if os.path.splitext(fname)[1].lower() in _IMAGE_EXTS:
                                first = os.path.join(folder, fname)
                                break
                    if first:
                        break
                except Exception:
                    pass
            if first:
                break
    if first and first != _SKIPPED["last"]:
        _SKIPPED["last"] = first
        log(f"no small picture for {first[:120]}")
    return first


def focused_fanart():
    """Return the best fanart path for the currently focused item (no poster)."""
    if xbmc.getCondVisibility("Window.IsActive(home)"):
        row_id = HOME.getProperty("masterwork.row") or ""
        if row_id.isdigit():
            for _at in ("fanart", "tvshow.fanart", "landscape", "tvshow.landscape"):
                art = xbmc.getInfoLabel(f"Container({row_id}).ListItem.Art({_at})")
                if art:
                    return art
    first = ""
    # 1. Episode containers: 5601 (SeriesPage episode row), 593 (TwoPaneList).
    for _cid in (5601, 593):
        for _prefix in ("Container.ListItem.Art", "ListItem.Art"):
            for _at in ("fanart", "tvshow.fanart"):
                _n = f"{_prefix}({_at})".replace(".", f"({_cid}).", 1)
                _v = _try_fanart(_n, first)
                if _v:
                    first, ret = _v
                    if ret is not None:
                        return ret
    # 2. Poster showcase containers: 591, 592, 594, 595.
    for _cid in (591, 592, 594, 595):
        for _prefix in ("Container.ListItem.Art", "ListItem.Art"):
            for _at in ("fanart", "tvshow.fanart"):
                _n = f"{_prefix}({_at})".replace(".", f"({_cid}).", 1)
                _v = _try_fanart(_n, first)
                if _v:
                    first, ret = _v
                    if ret is not None:
                        return ret
    # 3. General poster containers: 50-87.
    for _cid in range(50, 88):
        for _prefix in ("Container.ListItem.Art", "ListItem.Art"):
            for _at in ("fanart", "tvshow.fanart"):
                _n = f"{_prefix}({_at})".replace(".", f"({_cid}).", 1)
                _v = _try_fanart(_n, first)
                if _v:
                    first, ret = _v
                    if ret is not None:
                        return ret
    # 4. Fallback: current container / focused item (no explicit container ID).
    for name in ("Container.ListItem.Art(fanart)", "ListItem.Art(fanart)",
                 "Container.ListItem.Art(tvshow.fanart)", "ListItem.Art(tvshow.fanart)",
                 "ListItem.Property(Fanart_Image)", "Container.Art(fanart)"):
        art = xbmc.getInfoLabel(name)
        if art:
            return art
    return ""


def set_colour(colour, state):
    # Explicit empty string → clear all tint properties (e.g. when skin setting disables tint).
    if colour == "":
        HOME.clearProperty("masterwork.tint.slot")
        HOME.setProperty("masterwork.tint.ring1", "FF000000")
        HOME.setProperty("masterwork.tint.ring2", "FF000000")
        return

    if isinstance(colour, tuple):
        c1 = colour[0] or ""
        c2 = colour[1] or ""
        # (None, None) → return early without clearing existing ring1/ring2.
        if not c1 and not c2:
            return
    else:
        c1 = colour or ""
        c2 = ""

    if c1 == state["shown"]:
        # Same dominant hue as last item → skip ambient glow alternation,
        # but still restore ring1/ring2 (they are cleared on item/view transitions).
        HOME.setProperty("masterwork.tint.ring1", "FF" + c1)
        HOME.setProperty("masterwork.tint.ring2", "FF" + (c2 or c1))
        return

    state["shown"] = c1
    log(f"colour {c1 or '-'} / {c2 or '-'}")
    if not c1 and not c2:
        HOME.clearProperty("masterwork.tint.slot")
        HOME.setProperty("masterwork.tint.ring1", "FF000000")
        HOME.setProperty("masterwork.tint.ring2", "FF000000")
        return

    # Ambient glow slots (unchanged: alternates between a and b).
    if not c1:
        return
    slot = "b" if HOME.getProperty("masterwork.tint.slot") == "a" else "a"
    HOME.setProperty(f"masterwork.tint.{slot}", ALPHA + c1)
    HOME.setProperty("masterwork.tint.slot", slot)

    # Ring indicators (both colours from the current poster, full opacity).
    HOME.setProperty("masterwork.tint.ring1", "FF" + c1)
    HOME.setProperty("masterwork.tint.ring2", "FF" + (c2 or c1))


class TintJob:
    """The poster colour, one small step at a time (the MasterWork helper calls tick() about 4 times a second)."""

    def __init__(self):
        self.cache = Cache()
        self.state = {"art": "", "fanart": "", "since": 0.0, "done": "", "shown": None, "last_view": "", "last_item": ""}

    def wanted(self):
        return not xbmc.getCondVisibility("Skin.HasSetting(masterwork.tint.off) | Skin.HasSetting(masterwork.lite)")

    def active(self):
        return xbmc.getCondVisibility(f"[{ACTIVE}] + ![Player.HasVideo + Window.IsActive(fullscreenvideo)] + !Container.Scrolling")

    def tick(self):
        """One step; returns True while the colour is being followed (then the helper looks again soon)."""
        if not self.active():
            return False
        # Defensive: skip art-fetch / colour-extraction when focus is on nav buttons
        # (9340–9420). Prevents OOM from repeated poster loads during focus-bounce loops.
        try:
            fid = HOME.getFocusId()
        except RuntimeError:
            fid = 0
        if 9340 <= fid <= 9420:
            return False
        # Cache-clear trigger from Skin Settings → "Clear Focus Ring Cache".
        if HOME.getProperty("masterwork.tint.clear_cache"):
            HOME.clearProperty("masterwork.tint.clear_cache")
            self.cache.data.clear()
            try:
                xbmcvfs.delete(CACHE_FILE)
            except Exception:  # noqa: BLE001
                pass
            HOME.setProperty("masterwork.tint.ring1", "FF000000")
            HOME.setProperty("masterwork.tint.ring2", "FF000000")
            self.state["done"] = ""
            self.state["art"] = ""
            self.state["shown"] = None
            self.state["last_item"] = ""
            return True
        # Lightweight fanart tracker — before wanted() so blurbg always populates (even when tint is off).
        fanart = focused_fanart()
        if fanart != self.state["fanart"]:
            self.state["fanart"] = fanart
            blurbg.update(fanart)
        if not self.wanted():
            set_colour("", self.state)
            return False
        try:
            # Item-key tracking — detect when the user navigates to a different item.
            dbid = ""
            label = ""
            for dbid_key in ("Container.ListItem.DBID", "ListItem.DBID"):
                dbid = xbmc.getInfoLabel(dbid_key)
                if dbid:
                    break
            else:
                for label_key in ("Container.ListItem.Label", "ListItem.Label"):
                    label = xbmc.getInfoLabel(label_key)
                    if label:
                        break
                else:
                    label = ""
            # Include home row ID + focused container item label/art so random-sorted rows always update immediately.
            row_id = HOME.getProperty("masterwork.row") or ""
            if row_id.isdigit():
                r_label = xbmc.getInfoLabel(f"Container({row_id}).ListItem.Label") or label
                item_key = f"{row_id}:{r_label}"
            else:
                item_key = f"{row_id}:{dbid or label}" if row_id else (dbid or label)

            viewmode = xbmc.getInfoLabel("Container.Viewmode") or ""

            art = focused_art()
            if not art:
                return True
            now = time.time()
            state = self.state
            cur_key = art

            # View changed → clear rings, reset state, apply from cache immediately
            if viewmode != state.get("last_view"):
                HOME.setProperty("masterwork.tint.ring1", "FF000000")
                HOME.setProperty("masterwork.tint.ring2", "FF000000")
                state["done"] = ""
                state["shown"] = None
                state["since"] = now
                state["last_view"] = viewmode
                state["last_item"] = item_key
                state["art"] = cur_key
                cache_key = small_url(art) or art
                if self.cache.get(cache_key) is not None:
                    colour = colour_for(art, self.cache)
                    set_colour(colour, state)
                else:
                    set_colour("", state)
                    _queue_tint(art, self.cache, state)
                return True

            # Item changed → clear rings, reset state, apply from cache immediately
            if item_key and item_key != state.get("last_item"):
                HOME.setProperty("masterwork.tint.ring1", "FF000000")
                HOME.setProperty("masterwork.tint.ring2", "FF000000")
                state["done"] = ""
                state["shown"] = None
                state["since"] = now
                state["last_view"] = viewmode
                state["last_item"] = item_key
                state["art"] = cur_key
                cache_key = small_url(art) or art
                if self.cache.get(cache_key) is not None:
                    colour = colour_for(art, self.cache)
                    set_colour(colour, state)
                else:
                    set_colour("", state)
                    _queue_tint(art, self.cache, state)
                return True

            # Art changed (same view & item but different poster source)
            if cur_key != state["art"]:
                HOME.setProperty("masterwork.tint.ring1", "FF000000")
                HOME.setProperty("masterwork.tint.ring2", "FF000000")
                state["done"] = ""
                state["since"] = now
                state["shown"] = None
                state["art"] = cur_key
                cache_key = small_url(art) or art
                if self.cache.get(cache_key) is not None:
                    colour = colour_for(art, self.cache)
                    set_colour(colour, state)
                else:
                    set_colour("", state)
                    _queue_tint(art, self.cache, state)
                    _queue_tint(art, self.cache, state)
            elif art and art != state["done"]:
                cache_key = small_url(art) or art
                if self.cache.get(cache_key) is not None:
                    state["done"] = art
                    colour = colour_for(art, self.cache)
                    if colour:
                        set_colour(colour, state)
                elif now - state["since"] > 0.05:
                    _queue_tint(art, self.cache, state)
        except Exception as error:  # noqa: BLE001 - never let the helper die
            log(f"error: {error}")
        return True

    def save(self):
        self.cache.save()
