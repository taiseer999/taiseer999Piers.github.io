import json
import time

import xbmc
import xbmcaddon

ADDON = xbmcaddon.Addon()
SETTING_ID = "coreelec.amlogic.dolbyvision.vsvdb.minlum"


def log(msg):
    xbmc.log("[service.dvblacklevel] " + msg, xbmc.LOGINFO)


def rpc(method, params=None):
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(req)))
    except Exception as e:  # noqa
        log("rpc error: %s" % e)
        return {}


def get_level():
    r = rpc("Settings.GetSettingValue", {"setting": SETTING_ID})
    return r.get("result", {}).get("value")


def set_level(value):
    r = rpc("Settings.SetSettingValue", {"setting": SETTING_ID, "value": int(value)})
    return r.get("result") is True


def opt_int(key, default):
    try:
        return int(ADDON.getSetting(key))
    except Exception:  # noqa
        return default


def opt_bool(key, default):
    v = ADDON.getSetting(key)
    return default if v == "" else v.lower() == "true"


def is_plugin_stream(player, ppath):
    """Поток из add-on'а (YouTube и т.п.). getPlayingFile() у YouTube отдаёт не plugin://, а локальный прокси
    http://127.0.0.1:порт/..., поэтому проверяем и сам элемент, и адрес. Такие потоки перезапускать нельзя:
    после stop+open декодер AV1 зависал («video decoder returned error») и экран оставался чёрным."""
    if ppath.startswith("plugin://"):
        return True
    low = ppath.lower()
    if low.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1")):
        return True
    try:
        item = player.getPlayingItem()
        if item.getPath().startswith("plugin://"):
            return True
        if item.getProperty("inputstream") or item.getProperty("inputstreamaddon"):
            return True
    except Exception:  # noqa
        pass
    try:
        if xbmc.getInfoLabel("Player.FolderPath").startswith("plugin://"):
            return True
    except Exception:  # noqa
        pass
    return False


def _log_tail(nbytes=3000000):
    try:
        import xbmcvfs
        p = xbmcvfs.translatePath("special://logpath/kodi.log")
        with open(p, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - nbytes))
            return f.read().decode("utf-8", "replace")
    except Exception as e:  # noqa
        log("kodi.log read error: %s" % e)
        return ""


def youtube_stream_hdr():
    """HDR ли выбранный поток YouTube. Берём из kodi.log: ID выбранного представления (inputstream.adaptive)
    и строку таблицы потоков plugin.video.youtube с этим ID (колонка HDR = Y, кодек vp9.2 / av01...10 бит).
    Возвращает (True/False/None, описание). None — не удалось определить."""
    import re
    txt = _log_tail()
    ms = list(re.finditer(r"Selected representation\s+ID (\S+)", txt))
    if not ms:
        return None, "no selected representation in log"
    rid = ms[-1].group(1)
    head = txt[:ms[-1].start()]
    row = None
    for m in re.finditer(r"(?m)^.*_process_adaptive_streams\)\s+%s \|(.*)$" % re.escape(rid), head):
        row = m.group(1)
    if row is None:
        return None, "repr ID %s: no row in YouTube stream table" % rid
    cols = [c.strip() for c in row.split("|")]
    codec = cols[-1].lower() if cols else ""
    hdr_col = len(cols) > 3 and cols[3].upper() == "Y"
    m2 = re.search(r"av01\.\d\.\w+\.(\d\d)", codec)
    deep = bool(m2 and int(m2.group(1)) >= 10)
    vp92 = "vp9.2" in codec or "vp09.02" in codec
    hdr = hdr_col or deep or vp92
    return hdr, "ID %s, codec '%s', hdr_col=%s" % (rid, cols[-1] if cols else "", hdr_col)


def plugin_is_hdr():
    """(is_hdr, описание). Сначала HdrType Kodi (он надёжен, если не пуст), затем разбор потока YouTube из лога."""
    hdr = (xbmc.getInfoLabel("VideoPlayer.HdrType") or "").strip()
    for _ in range(6):
        if hdr:
            break
        xbmc.sleep(250)
        hdr = (xbmc.getInfoLabel("VideoPlayer.HdrType") or "").strip()
    if hdr and hdr.lower() not in ("sdr", "none"):
        return True, "HdrType=%r" % hdr
    res, why = youtube_stream_hdr()
    if res is None:
        return False, "HdrType empty, %s -> SDR" % why
    return res, "HdrType empty, %s" % why


class Mon(xbmc.Player):
    def __init__(self):
        super().__init__()
        self.restarting_since = 0
        self.resume = None
        self.ours = False      # ближайший onPlayBackStopped вызван нашим stop()
        self.cancel = False    # пользователь сам остановил воспроизведение во время перезапуска

    def onPlayBackStopped(self):
        if self.ours:
            self.ours = False
        else:
            self.cancel = True
            self.restarting_since = 0
            self.resume = None

    def onAVStarted(self):
        try:
            self.handle()
        except Exception as e:  # noqa
            log("error: %s" % e)

    def handle(self):
        if not self.isPlayingVideo():
            return
        # Second start after our own restart: only restore position.
        if self.restarting_since and time.time() - self.restarting_since < 60:
            self.restarting_since = 0
            if self.resume:
                xbmc.sleep(500)
                self.seekTime(self.resume)
            self.resume = None
            return
        self.restarting_since = 0

        try:
            ppath = self.getPlayingFile()
        except Exception:  # noqa
            ppath = ""
        if is_plugin_stream(self, ppath):
            # HdrType у потоков add-on'ов (YouTube) часто пуст даже для HDR, поэтому смотрим несколько признаков.
            fixed = opt_int("plugin_level", -1)
            if fixed >= 0:
                target, why = fixed, "fixed plugin_level"
            else:
                is_hdr, sig = plugin_is_hdr()
                target = opt_int("hdr_level", 1) if is_hdr else opt_int("sdr_level", 4)
                why = "auto %s (%s)" % ("HDR" if is_hdr else "SDR", sig)
            cur = get_level()
            if cur != target and set_level(target):
                log("plugin stream: level %s -> %s, %s (no restart)" % (cur, target, why))
                if opt_bool("restart_plugin", False):
                    self.restart()
            else:
                log("plugin stream: level %s kept, target %s, %s" % (cur, target, why))
            return

        xbmc.sleep(300)
        hdr = xbmc.getInfoLabel("VideoPlayer.HdrType").strip()
        is_hdr = bool(hdr)
        target = opt_int("hdr_level", 1) if is_hdr else opt_int("sdr_level", 4)
        cur = get_level()
        log("HdrType='%s' -> %s, current=%s target=%s" %
            (hdr, "HDR" if is_hdr else "SDR", cur, target))
        if cur == target:
            return
        if not set_level(target):
            log("failed to set %s" % SETTING_ID)
            return
        if not opt_bool("restart", True):
            log("level changed, restart disabled: applies from next video")
            return
        try:
            path = self.getPlayingFile()
        except Exception:  # noqa
            path = ""
        if is_plugin_stream(self, path) and not opt_bool("restart_plugin", False):
            log("plugin stream (YouTube etc.): not restarting, level applies from next video")
            return
        self.restart()

    def restart(self):
        try:
            path = self.getPlayingFile()
            item = self.getPlayingItem()
            t = self.getTime()
        except Exception as e:  # noqa
            log("cannot restart: %s" % e)
            return
        self.resume = t if t > 5 else None
        # Запоминаем место в очереди: self.play(path) играет файл «вне плейлиста» и ломает очередь
        # (Phone Remote и сам Kodi теряют список, переключиться на другой файл нельзя).
        slot = self.queue_slot(path)
        self.restarting_since = time.time()
        self.cancel = False
        log("restarting playback to apply black level, resume=%s, queue slot=%s" % (self.resume, slot))
        self.ours = True
        self.stop()
        # Ждём, пока плеер реально закрылся и Kodi закончил смену режима/DV-линка (иначе экран остаётся чёрным)
        t0 = time.time()
        while xbmc.getCondVisibility("Player.HasMedia") and time.time() - t0 < 10:
            xbmc.sleep(100)
        xbmc.sleep(max(500, opt_int("restart_delay", 2500)))
        self.ours = False
        if self.cancel:
            log("restart cancelled: playback was stopped by the user")
            self.restarting_since = 0
            self.resume = None
            return
        for attempt in (1, 2):
            self.restarting_since = time.time()
            if slot:
                rpc("Player.Open", {"item": {"playlistid": slot[0], "position": slot[1]}})
            else:
                self.play(path, item)
            # ждём старт видео; если не стартовало — одна повторная попытка
            t0 = time.time()
            while time.time() - t0 < 15:
                xbmc.sleep(250)
                if self.cancel or self.isPlayingVideo():
                    return
            log("restart attempt %d: playback did not start" % attempt)

    def queue_slot(self, path):
        """(playlistid, position) текущего файла в очереди Kodi, если он там действительно есть; иначе None."""
        try:
            r = rpc("Player.GetProperties", {"playerid": 1, "properties": ["position", "playlistid"]}).get("result", {})
            pos, plid = r.get("position", -1), r.get("playlistid", 1)
            if not isinstance(pos, int) or pos < 0 or plid is None or plid < 0:
                return None
            its = rpc("Playlist.GetItems", {"playlistid": plid, "properties": ["file"],
                                            "limits": {"start": pos, "end": pos + 1}}).get("result", {}).get("items") or []
            if its and its[0].get("file") == path:
                return (plid, pos)
        except Exception as e:  # noqa
            log("queue_slot error: %s" % e)
        return None


if __name__ == "__main__":
    monitor = xbmc.Monitor()
    player = Mon()
    log("started")
    while not monitor.abortRequested():
        if monitor.waitForAbort(2):
            break
