"""Kodi's own picture of the video, for boxes without Amlogic's chip (LibreELEC on a PC): see capture.LIVE. By frodo19.

Only Kodi itself can take it (xbmc.RenderCapture), so this runs in the service, in a thread. The processes that measure the picture
(capture.Camera) say which sizes they want by touching a file for each, and read what is left for them in the same folder: a header
(capture.Camera._HEAD) and the points, blue, green and red of each. Only what is wanted is taken, and only while a video plays.
"""

import contextlib
import os
import select
import struct
import subprocess
import threading
import time

import xbmc

import capture

AGE = 3.0  # seconds a size is still wanted after its file was touched
IDLE = 0.4  # seconds between two looks while there is nothing to take
WAIT = 100  # milliseconds Kodi may take for a picture
HEAD = capture.Camera._HEAD


class Grabber(threading.Thread):
    def __init__(self, log):
        super().__init__(name="spatialvision-live", daemon=True)
        self._log, self._halt = log, threading.Event()
        self._eyes, self._count, self._failed = {}, 0, 0.0

    def run(self):
        try:
            os.makedirs(capture.LIVE_DIR, exist_ok=True)
            self._clean()
        except OSError as err:
            self._log("picture analysis: no place for Kodi's pictures: %s" % err)
            return
        player = xbmc.Player()
        while not self._halt.is_set():
            try:
                sizes = self._wanted() if player.isPlayingVideo() else []
                if not sizes:
                    self._halt.wait(IDLE)
                    continue
                began = time.monotonic()
                for size in sizes:
                    self._take(size)
                self._halt.wait(max(0.0, 0.02 - (time.monotonic() - began)))
            except Exception as err:  # never ends the add-on's service
                if time.monotonic() - self._failed > 60:
                    self._log("picture analysis: Kodi's picture: %s" % err)
                self._failed = time.monotonic()
                self._halt.wait(1.0)

    def end(self):
        self._halt.set()

    def _clean(self):
        for name in os.listdir(capture.LIVE_DIR):
            try:
                os.remove(os.path.join(capture.LIVE_DIR, name))
            except OSError:
                pass

    @staticmethod
    def _wanted():
        now, sizes = time.time(), []
        for name in os.listdir(capture.LIVE_DIR):
            if name.startswith("want-"):
                try:
                    wide, _, high = name[5:].partition("x")
                    if now - os.stat(os.path.join(capture.LIVE_DIR, name)).st_mtime < AGE:
                        sizes.append((int(wide), int(high)))
                except (OSError, ValueError):
                    pass
        return sizes

    def _take(self, size):
        wide, high = size
        eye = self._eyes.setdefault(size, xbmc.RenderCapture())
        eye.capture(wide, high)
        data = None
        for _ in range(4):
            try:
                data = eye.getImage(WAIT)
            except TypeError:
                data = eye.getImage()
            if data and len(data) >= wide * high * 4:
                break
            data = None
        if not data or (getattr(eye, "getWidth", lambda: wide)(), getattr(eye, "getHeight", lambda: high)()) != (wide, high):
            return
        data = bytes(data)[: wide * high * 4]  # blue, green, red, opaque, as Kodi names it (capture.Camera wants the first three)
        points = bytearray(wide * high * 3)
        for colour in range(3):
            points[colour::3] = data[colour::4]
        self._count += 1
        path = os.path.join(capture.LIVE_DIR, "frame-%dx%d" % (wide, high))
        file = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            os.pwrite(file, HEAD.pack(b"picture1", wide, high, 0), 0)  # unreadable while the points are written
            os.pwrite(file, points, HEAD.size)
            os.pwrite(file, HEAD.pack(b"picture1", wide, high, self._count), 0)
        finally:
            os.close(file)


class Vdin(Grabber):
    """The same on CoreELEC 22, where Kodi's own picture is made SDR: resources/vdin/sv-vdin reads the video's own from the chip, and
    leaves it in that folder itself. Here it is only started, with the sizes that are wanted and the film's curve (`curve()`), and ended:
    it runs while a video plays and somebody looks at what is measured, no longer. (A closed input ends it, should Kodi be gone.)"""

    LOOK, AGAIN, REST = 0.25, 2.0, 60.0  # seconds: between two looks, before it is started again, and once that was in vain
    TRIES = 3

    def __init__(self, log, curve):
        super().__init__(log)
        self._curve = curve
        self._process, self._for, self._ended, self._failed_times, self._rest = None, None, 0.0, 0, 0.0

    def run(self):
        try:
            os.makedirs(capture.LIVE_DIR, exist_ok=True)
            self._clean()
            if not os.access(capture.VDIN_TOOL, os.X_OK):  # Kodi unpacks an add-on without that right
                os.chmod(capture.VDIN_TOOL, 0o755)
        except OSError as err:
            self._log("picture analysis: the chip's copy cannot be read: %s" % err)
            return
        player = xbmc.Player()
        try:
            while not self._halt.is_set():
                try:
                    self._look(player)
                except Exception as err:  # never ends the add-on's service
                    if time.monotonic() - self._failed > 60:
                        self._log("picture analysis: the chip's copy: %s" % err)
                    self._failed = time.monotonic()
                self._halt.wait(self.LOOK)
        finally:
            self._stop()

    def _look(self, player):
        sizes, curve = sorted(self._wanted(), reverse=True)[:2] if player.isPlayingVideo() else [], self._curve()
        wanted = (curve, *sizes) if sizes and curve else None
        self._hear()
        if self._process and self._process.poll() is not None:
            self._hear()
            self._process.stdout.close()
            self._process.stdin.close()
            self._process, self._ended = None, time.monotonic()
            self._forget()
            self._failed_times += 1
            if self._failed_times >= self.TRIES:
                self._failed_times, self._rest = 0, self._ended + self.REST
        if self._process and wanted != self._for:
            self._stop()
        now = time.monotonic()
        if wanted != self._for:
            self._for, self._failed_times, self._rest, self._ended = wanted, 0, 0.0, 0.0
        if wanted and not self._process and now >= self._rest and now - self._ended >= self.AGAIN:
            env = {name: value for name, value in os.environ.items() if not name.startswith("PYTHON") and name != "LD_PRELOAD"}
            env.update(GOMP_SPINCOUNT="0", OMP_WAIT_POLICY="passive")  # its threads sleep between two pictures
            self._process = subprocess.Popen([capture.VDIN_TOOL, capture.LIVE_DIR, curve, *("%dx%d" % size for size in sizes)], env=env,
                                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            os.set_blocking(self._process.stdout.fileno(), False)

    def _hear(self):
        while self._process and select.select([self._process.stdout], [], [], 0)[0]:
            told = self._process.stdout.read(4096)
            if not told:
                return
            for line in told.decode("utf-8", "replace").splitlines():
                self._log("picture analysis: %s" % line)

    def _stop(self):
        process, self._process = self._process, None
        if not process:
            return
        try:
            process.stdin.close()
            process.wait(1.5)
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
            try:
                process.wait(1.0)
            except subprocess.TimeoutExpired:
                process.kill()
        process.stdout.close()
        self._forget()

    @staticmethod
    def _forget():
        """Take away the last pictures: the next to look would have them first."""
        for name in os.listdir(capture.LIVE_DIR):
            if name.startswith("frame-"):
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(capture.LIVE_DIR, name))

    def end(self):
        super().end()
        self.join(4.0)
