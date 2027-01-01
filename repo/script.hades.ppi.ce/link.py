"""How fast the film arrives, and how full the cache of Kodi has been: looked at once a second by the service.

Kodi has no speed to tell. This one is counted by the network card: all that the box receives, which is the film and little else
while a film plays. With the cache full Kodi takes only what the film needs, so the top speed says more about the connection.
"""
import collections

REMOTE = ('http', 'https', 'ftp', 'ftps', 'sftp', 'smb', 'nfs', 'dav', 'davs', 'plugin', 'upnp')
OVER, SETTLE = 4.0, 8.0  # seconds: a speed is the mean of these; after a start or a jump the cache fills again


def remote(path):
    return path.partition('://')[0].lower() in REMOTE if '://' in path else False


def received(text):
    """The bytes that came in, from /proc/net/dev; a tunnel counts again what came through the card, so the card with the most."""
    most = None
    for line in text.splitlines():
        name, colon, rest = line.partition(':')
        name, numbers = name.strip(), rest.split()
        if colon and numbers and numbers[0].isdigit() and name != 'lo':
            most = max(most or 0, int(numbers[0]))
    return most


class Link:
    def __init__(self):
        self.seen = collections.deque()
        self.now = self.top = 0.0
        self.least = self.least_at = self.calm = self.last = self.ahead = None
        self.full = False

    def take(self, now, count, film, level, moving, ahead=None):
        """count: received(); film: where it is; level: of the cache, in percent, or None; moving: it jumps, waits or stands;
        ahead: the seconds of the film that are here already."""
        jumped = self.last is not None and not -0.5 <= film - self.last[1] <= now - self.last[0] + 2.0
        self.last = (now, film)
        if self.calm is None or jumped or moving:
            self.calm = now
            self.full = False
        # (after a start or a jump the cache is empty, which says nothing: it counts once it has been filled, or after a minute)
        self.full = self.full or level is not None and level >= 60 or now - self.calm >= 60
        if ahead is not None and self.full and now - self.calm >= SETTLE and (self.least is None or ahead < self.least):
            self.least, self.least_at = ahead, film
        self.ahead = ahead
        if count is None:
            return
        if self.seen and (count < self.seen[-1][1] or now - self.seen[-1][0] > 5.0):  # the card began again, or nobody looked
            self.seen.clear()
        self.seen.append((now, count))
        while now - self.seen[0][0] > OVER:
            self.seen.popleft()
        passed = now - self.seen[0][0]
        if passed >= OVER / 2:
            self.now = (count - self.seen[0][1]) * 8 / passed / 1e6
            self.top = max(self.top, self.now)

    def report(self):
        return {'now': round(self.now, 1), 'top': round(self.top, 1), 'least': None if self.least is None else int(self.least),
                'ahead': None if self.ahead is None else int(self.ahead),
                'at': round(self.least_at) if self.least_at is not None else 0}


def verdict(need, now, top, level):
    """'plenty', 'enough', 'tight' or 'short'; '' where nothing is known. need: what the film takes, Mb/s."""
    if level is not None and level >= 80:
        return 'plenty'  # it came faster than the film goes
    if not need or not top:
        return ''
    if top >= need * 1.5:
        return 'plenty'
    if top >= need * 1.1:
        return 'enough'
    return 'short' if level is not None and level < 20 and now < need else 'tight'
