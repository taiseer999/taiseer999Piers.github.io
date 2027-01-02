# -*- coding: utf-8 -*-
"""MasterWork: our own scripts first. Import this before any other MasterWork module.

Kodi runs RunScript(special://skin/scripts/...) without an add-on, so it puts every installed Python module add-on on
sys.path. One of them can hold a module with the same name as ours: service.upnext has its own settings.py, which was
then loaded instead of the skin's, startup.py stopped and the helper that fills the widgets never started.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [_HERE] + [p for p in sys.path if os.path.abspath(p or ".") != _HERE]
