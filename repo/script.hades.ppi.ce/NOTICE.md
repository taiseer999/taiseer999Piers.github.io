# Notice

**Add-on code** (`*.py`, `settings.xml`, language file, icon, fanart, the rounded panel textures): written for this
project, GPL-2.0-only (see `LICENSE`).

**Panel layout and texts** (`resources/template/*.xml`, `resources/skins/Default/1080i/*.xml`): derived from the
player information panel of LibreELEC Hades (https://github.com/hadesdevls/LibreELEC-Hades), which is itself derived
from Kodi's skin Estuary (by phil65, Team Kodi; code GPL-2.0). The texts are those of Hades.
This project is not affiliated with or endorsed by Hades, LibreELEC or Team Kodi.

**Estuary media** (`resources/skins/Default/media/DefaultIcon*.png`, `buttons-roundbutton-fo.png`,
`icons-menumarks-tick.png`): copies of Estuary artwork by phil65 / Team Kodi, licensed under CC BY-SA 4.0
(https://creativecommons.org/licenses/by-sa/4.0/); these files remain under that licence.

**Fonts**: Hades Sans (Regular, Medium), made by LibreELEC Hades out of Jost (Copyright 2020 The Jost Project Authors) and
Noto Sans (Copyright 2015 Google Inc.), SIL Open Font License 1.1. Bundled unmodified, with the licence text beside them:
`resources/skins/Default/fonts/HadesSans-OFL.txt`.
The service (or the button in the settings) copies the two files unmodified into the fonts folder of the
skin in use (as `hppi-HadesSans-*.ttf`) and the "remove" button deletes them again; the licence applies to these copies too.

**Mobile-app server** (`web.py`, `media.py`): an independent implementation of the HTTP/JSON interface of the TinyPPI
Mobile app (https://github.com/CE-Repo/tinyppi-mobile: `/api/hello`, `/api/state`, `/api/stream`, `/api/history`).
No code or artwork of the TinyPPI add-on or app is used.

**Screenshots** (`docs/`): the panel over a darkened, blurred video frame; the frame belongs to its rights holder and
is shown only as background of the panel.


## CoreELEC port

Made from script.hades.ppi.window 1.5.0 by Frodo19 (https://github.com/frodo19/script.hades.ppi.window), changed for
CoreELEC 22 in December 2026: `ceinfo.py` and `edid.py` are new and work the values out from CoreELEC, `default.py`,
`skinfile.py`, `win.py`, `service.py`, `web.py`, `look.py`, `hvars.py`, the settings and the window files are changed; the
video analyser and the other parts that need the Hades core are left out. GPL-2.0-only, as the original.

`resources/media/shapes/*.png` and the texts written out in the window files are from LibreELEC Hades
(https://github.com/hadesdevls/LibreELEC-Hades), under the licences named there (GPL-2.0-only, artwork CC BY-SA 4.0).

**1.5.0.2** (January 2027): `filmwatch.py` is new: where the file comes from, the real shape of the film and what happened
while it played follow the rules of LibreELEC Hades 3.1 (`FileOrigin.h`, `FilmShape.h`, `PlaybackLedger.h`;
GPL-2.0-or-later), written again in Python. Several texts are those of Hades 3.1.

**1.6.0.1** (January 2027): the window files are made again from `system/hades/DialogHadesPlayerInfo.xml` and
`HadesIncludes.xml` of LibreELEC Hades 3.1 (GPL-2.0-only), changed for CoreELEC. `resources/media/room/*.png` are drawn with
its room of the speakers (`room.glsl`, `HadesSoundRoom*.h/.cpp`; GPL-2.0-or-later), a picture for each speaker. `graph.py`
draws the brightness of the film on the scale that Hades has.

**1.6.1.0** (January 2027): `resources/media/turn/*/*.jpg` are pictures of the same room while it turns and while light goes
over its floor, drawn with the unchanged `room.glsl` and `HadesSoundRoom*.h/.cpp` of LibreELEC Hades 3.1 (GPL-2.0-or-later),
with levels made up for it: they do not show what sounds.

**1.7.0.0** (January 2027): `link.py` and `output.py` are new, written for CoreELEC. The template has the
places of the speakers while the room turns, worked out with the camera of `HadesSoundRoom*.h/.cpp`.

**1.8.0.0** (January 2027): `picture.py` is new, written for CoreELEC; its curve of brightness is the one of
`xbmc/utils/AMLCaptureConvert.cpp` of CoreELEC's Kodi (GPL-2.0-or-later), gone back. `resources/media/turn/screen.*` say
where the television stands in the pictures of the room, and the lines in `resources/media/room/*_n.png` are drawn anew.
