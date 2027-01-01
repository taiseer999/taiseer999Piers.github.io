"""Many questions to Kodi in one.

All the add-ons of Kodi share one lock of Python. Each call of xbmc lets go of it and has to wait for it again, and while
another add-on works hard that is some milliseconds every time: the several hundred labels and conditions of this window took
ten seconds then. Kodi answers them all in one call of its JSON-RPC.
"""
import contextlib
import json
import threading

import xbmc

_here = threading.local()  # the answers, in the thread that asked


def call(requests):
    """Several (method, params) in one call: what each one gave, or None."""
    try:
        got = json.loads(xbmc.executeJSONRPC(json.dumps(
            [{'jsonrpc': '2.0', 'id': i, 'method': m, 'params': p} for i, (m, p) in enumerate(requests)])))
        by = {g.get('id'): g.get('result') for g in got}
    except Exception:  # not the answer that was asked for: each one is asked by itself then
        return [None] * len(requests)
    return [by.get(i) for i in range(len(requests))]


@contextlib.contextmanager
def of(labels, conditions):
    """Within this, label() and yes() have the answers already. What is not among them is asked as before."""
    if getattr(_here, 'labels', None) is not None:  # (it is within another one, which has them)
        yield
        return
    a, b = call([('XBMC.GetInfoLabels', {'labels': sorted(set(labels))}), ('XBMC.GetInfoBooleans', {'booleans': sorted(set(conditions))})])
    _here.labels, _here.conditions = a or {}, b or {}
    try:
        yield
    finally:
        _here.labels = _here.conditions = None


def label(name):
    """'' for one this Kodi does not know (xbmc.getInfoLabel gives the text back then)."""
    got = (getattr(_here, 'labels', None) or {}).get(name)
    val = (xbmc.getInfoLabel(name) if got is None else got) or ''
    val = val.strip()
    return '' if val.lower() == name.strip().lower() else val


def yes(condition):
    got = (getattr(_here, 'conditions', None) or {}).get(condition)
    return bool(xbmc.getCondVisibility(condition)) if got is None else bool(got)
