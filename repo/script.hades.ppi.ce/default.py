import sys

import xbmc
import xbmcaddon

import win

PATH = xbmcaddon.Addon().getAddonInfo('path')

arg = sys.argv[1] if len(sys.argv) > 1 else ''
if arg == 'reset':
    import xbmcgui
    import look
    L = xbmcaddon.Addon().getLocalizedString
    if xbmcgui.Dialog().yesno('Hades PPI', L(32064)):
        xbmc.executebuiltin('Dialog.Close(addonsettings,true)')
        look.reset_look(PATH)
        xbmcgui.Dialog().notification('Hades PPI', L(32063), xbmcgui.NOTIFICATION_INFO, 3000)
elif arg == 'dvoutput':
    import output
    output.choose()
elif arg in ('line', 'report'):
    import output
    getattr(output, arg)()
elif arg in ('upscaler', 'remedy'):
    import output
    todo = win._home().getProperty('hades.sum.todo')
    output.leave(win.CLOSE, win.is_open, 'ActivateWindow(%s)' % (
        'osdvideosettings' if arg == 'upscaler' else 'systemsettings' if todo in ('passthrough', 'codec') else 'playersettings'))
elif arg in ('fonts_install', 'fonts_remove'):
    import skinfile
    (skinfile.install if arg == 'fonts_install' else skinfile.remove)(PATH)
else:
    # the key that opened the player information (or by hand, from Programs): this window, directly
    win.show(PATH)
