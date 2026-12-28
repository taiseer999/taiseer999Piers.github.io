Audio engine bundled with this edition of Spatial Vision (64-bit ARM Linux, glibc 2.38 or later).

These are the unmodified programs of omniphony-bundle-9, built by the CoreELEC p3i project:
https://github.com/v-lix/CoreELEC/releases/tag/omniphony-bundle-9
(the glibc, libgcc and PCM bridge of that bundle are left out: the system's own libraries are used)

liborender.so - Omniphony, GPL-3.0-or-later
  https://github.com/v-lix/Omniphony/tree/50b142c0d6484734261343f6394bf886370b6aca
libharletty_dolby_bridge.so, libharletty_dts_bridge.so - harletty-bridge, GPL-3.0-or-later
  https://github.com/v-lix/harletty-bridge/tree/0bb9227efb270189f0ddae4af4f57f365fc2b15e
omniphony-helper - GPL-2.0-or-later, source beside it: omniphony-helper.c
  https://github.com/pannal/CoreELEC

Changes to the add-on itself: resources/lib/engine.py uses this engine when the system has none.
