"""What CoreELEC 22 tells of the video's light. It has not the labels of the Kodi for these boxes the add-on was made with,
Player.Process(video.dovi.*) and (video.hdr.*), but one with all of it as the video has it, Player.Process(video.sidedata), in JSON:
the Dolby Vision configuration record, the RPU of the picture on the screen, HDR10's mastering display and light levels. Here that is
told in the words of those labels, for picturefacts.py and infofacts.py.

The RPU is read by script.module.sidedata, which comes with TinyPPI; without it, only what stands in the records of a fixed form is told
(the profile, the level, the layers, HDR10's metadata). What is not told is left out, nothing is made up.
"""

import base64
import json
import threading

NAME = "video.sidedata"
LABEL = "Player.Process(%s)" % NAME
MEBI = 1048576.0  # Kodi's "Mb/s" of these labels
SPACES = (("P3", (13250, 34500, 7500, 3000, 34000, 16000)), ("BT.2020", (8500, 39850, 6550, 2300, 35400, 14600)), ("BT.709", (15000, 30000, 7500, 3000, 32000, 16500)))
_lock = threading.Lock()
_kept = {"raw": None, "told": {}, "film": None, "source": {}}
_reader = [None, False]  # script.module.sidedata's, and whether it was looked for


def _say(text):
    try:
        import xbmc

        xbmc.log("[service.spatialvision] " + text, xbmc.LOGINFO)
    except Exception:  # noqa: BLE001 - no Kodi, in the tests
        pass


def _parse(raw):
    if not _reader[1]:
        _reader[1] = True
        try:
            from sidedata import parse_sidedata

            _reader[0] = parse_sidedata
            _say("Dolby Vision metadata: read with script.module.sidedata")
        except Exception as err:  # noqa: BLE001 - not there, or its library does not load
            _reader[0] = None
            _say("Dolby Vision metadata: only the profile and the layers, script.module.sidedata cannot be used: %r" % err)
    if _reader[0] is None:
        return {}
    try:
        return _reader[0](raw) or {}
    except Exception:  # noqa: BLE001 - one picture's it cannot read
        return {}


def reads_all():
    """Whether script.module.sidedata is there; None before the first video."""
    return _reader[0] is not None if _reader[1] else None


def _bytes(text):
    try:
        return base64.b64decode(text or "")
    except (ValueError, TypeError):
        return b""


def _text(value):
    """A number as a label has it: no thousands' comma, no "1e-04"."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return ("%.6f" % value).rstrip("0").rstrip(".") or "0"
    return ""


def _of(block, *names):
    """The first of those that is a number there."""
    for name in names:
        value = block.get(name) if isinstance(block, dict) else None
        if isinstance(value, (int, float)):
            return value
    return None


def words(raw):
    """{the label's name, as "video.dovi.profile": its text} from that JSON; {} if there is none."""
    if not raw or not raw.startswith("{"):
        with _lock:
            _kept.update(raw=None, told={}, film=None, source={})
        return {}
    with _lock:
        if raw != _kept["raw"]:
            try:
                _kept["told"] = _words(raw)
            except Exception:  # noqa: BLE001 - as if it told nothing
                _kept["told"] = {}
            _kept["raw"] = raw
        return _kept["told"]


def _words(raw):
    js, found = json.loads(raw), {}

    def put(name, value):
        text = value if isinstance(value, str) else _text(value)
        if text:
            found["video." + name] = text

    film = js.get("dovi.config"), js.get("mdcv"), js.get("cll")
    if film != _kept["film"]:
        _kept.update(film=film, source={})
    more, flags = _parse(raw), js.get("flags") or []
    # HDR10's: always of the same form
    disp, light = _bytes(js.get("mdcv")), _bytes(js.get("cll"))
    if len(disp) >= 24:
        most, least = (int.from_bytes(disp[at:at + 4], "big") / 10000.0 for at in (16, 20))
        if most:
            put("hdr.has.mdcv", 1), put("hdr.max.lum", most), put("hdr.min.lum", least)
        seen = [int.from_bytes(disp[at:at + 2], "big") for at in range(0, 12, 2)]
        put("hdr.colour.primaries", next((name for name, those in SPACES if all(abs(a - b) <= 100 for a, b in zip(seen, those))), ""))
    if len(light) >= 4:
        put("hdr.has.cll", 1), put("hdr.max.cll", light[0] << 8 | light[1]), put("hdr.max.fall", light[2] << 8 | light[3])
    record, rpu = _bytes(js.get("dovi.config")), more.get("rpu") or {}
    if len(record) < 5 and not js.get("dovi.rpu"):
        return found
    put("source.hdr.type", "Dolby Vision")
    if js.get("hdr10plus"):
        put("source.additional.hdr.type", "HDR10+")
    layer = str((rpu.get("header") or {}).get("el_type") or "").lower()
    layer = {"fel": "full", "mel": "minimum"}.get(layer, "")
    if len(record) >= 5:
        profile, level, main = record[2] >> 1, (record[2] & 1) << 5 | record[3] >> 3, record[4] >> 4
    else:
        profile, level, main = _of(rpu, "profile") or 0, 0, 0
    put("source.dovi.profile", profile), put("source.dovi.bl.signal.compatibility", main), put("dovi.level", level)
    put("source.dovi.el.type", layer)
    if profile in (5, 7, 8, 10):
        put("bit.depth", 10)  # Dolby Vision has those in 10 bits, and in no other
    if "rpu-removed" not in flags:  # else it is played as what its main layer is
        put("hdr.type", "Dolby Vision")
        changed = "converted" in flags and profile == 7
        put("dovi.profile", 8 if changed else profile), put("dovi.bl.signal.compatibility", 1 if changed else main)
        put("dovi.el.type", "" if changed else layer)
    if len(record) >= 5:
        put("dovi.bl.present", record[3] & 1), put("dovi.el.present", record[3] >> 1 & 1), put("dovi.rpu.present", record[3] >> 2 & 1)
    put("dovi.dual.track", {"st-dl": "ST-DL", "dt-dl": "DT-DL"}.get(js.get("structure"), ""))
    if not rpu:
        return found
    if rpu.get("cm_version"):
        put("dovi.meta.version", "CMv%s" % rpu["cm_version"])
    # Only some pictures say on what display it was mastered: kept for the others
    _kept["source"] = source = rpu.get("source") or _kept["source"]
    for which in ("min", "max"):
        put("dovi.source.%s.nits" % which, _of(source, which + "_nits")), put("dovi.source.%s.pq" % which, _of(source, which + "_pq"))
    for which in ("min", "avg", "max"):
        put("dovi.l1.%s.pq" % which, _of(rpu.get("l1"), which + "_pq")), put("dovi.l1.%s.nits" % which, _of(rpu.get("l1"), which + "_nits"))
    sides = {side: _of(rpu.get("l5"), side) for side in ("left", "right", "top", "bottom")}
    if None not in sides.values():
        put("dovi.has.l5", 1)
        for side, lines in sides.items():
            put("dovi.l5.%s.offset" % side, lines)
    six = rpu.get("l6")
    if six:
        put("dovi.has.l6", 1), put("dovi.l6.max.cll", _of(six, "max_cll")), put("dovi.l6.max.fall", _of(six, "max_fall"))
        for which in ("min", "max"):
            put("dovi.l6.%s.lum" % which, _of(six, which + "_lum_nits", which + "_nits", which + "_luminance"))
    return found


def rates(told):
    """The bitrates and the queues, as CoreELEC 22 calls them, by the names this add-on has for them. `told`: {its name: its text}. Kodi writes
    the unit in its own language: only the number is read."""
    found = {}
    for name, mine, unit in (("videolivebitrate", "video.live.bit.rate", MEBI), ("audiolivebitrate", "audio.live.bit.rate", 1024.0)):
        try:
            value = float((told.get(name) or "").replace(",", "").split()[0]) * unit
        except (ValueError, IndexError):
            continue
        if value:
            found[mine] = str(int(value))
    return found
