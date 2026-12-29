"""The user's choices (resources/settings.xml). Read fresh every time: a change counts at once."""
import xbmc
import xbmcaddon

# what is skipped: AUTO = the button counts down and skips by itself, BUTTON = only on OK, OFF = never offered
AUTO, BUTTON, OFF = 0, 1, 2


def number(name, default):
    try:
        return int(xbmcaddon.Addon('script.plexux.helper').getSetting(name))
    except (AttributeError, TypeError, ValueError):
        return default


def flag(name, default):
    try:
        value = xbmcaddon.Addon('script.plexux.helper').getSetting(name)
    except AttributeError:
        return default
    return value == 'true' if value else default


def apply_to_skin():
    """Choices that Arctic Fuse's part of the skin reads as skin settings."""
    for name, setting in (('neutral_start', 'Startup.Neutral'), ('seasonal', 'SeasonalTheme.Enable')):
        wanted = flag(name, False)
        if wanted != xbmc.getCondVisibility(f'Skin.HasSetting({setting})'):
            xbmc.executebuiltin(f'Skin.SetBool({setting})' if wanted else f'Skin.Reset({setting})')
