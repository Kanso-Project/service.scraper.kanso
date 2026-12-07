# -*- coding: utf-8 -*-
"""Kodi executable entrypoint for service.scraper.kanso settings actions.

Lives at the add-on root (outside lib/) so it never shadows another add-on's
`default.py` on sys.path when imported via `xbmc.python.module`.
"""

import os
import sys
import urllib.parse

_LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib')
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

import kanso  # noqa: E402
from kanso import sources_kanso  # noqa: E402
from kanso.modules import control  # noqa: E402


def _render_program_menu(handle, base_url='plugin://service.scraper.kanso/'):
    """Render a clean Kodi Program Add-on menu so opening plugin://service.scraper.kanso/ never triggers GetDirectory errors."""
    import xbmcgui
    import xbmcplugin

    addon_dir = os.path.dirname(os.path.abspath(__file__))
    icon_path = os.path.join(addon_dir, 'icon.png')
    fanart_path = os.path.join(addon_dir, 'fanart.png')
    art = {}
    if os.path.exists(icon_path):
        art['icon'] = icon_path
        art['thumb'] = icon_path
    if os.path.exists(fanart_path):
        art['fanart'] = fanart_path

    menu_items = (
        ('Open Scraper Settings', 'action=openSettings'),
        ('Provider Health Check', 'action=healthCheck'),
        ('Enable All Torrent Providers', 'action=toggleAllTorrent&setting=true'),
        ('Reset Providers to Defaults', 'action=Defaults'),
        ('Clear Scraper Caches & Mirror Failures', 'action=clearCache'),
    )
    prefix = str(base_url or 'plugin://service.scraper.kanso/')
    for label, qs in menu_items:
        li = xbmcgui.ListItem(label=label)
        if art:
            li.setArt(art)
        xbmcplugin.addDirectoryItem(handle, f'{prefix}?{qs}', li, isFolder=False)
    xbmcplugin.endOfDirectory(handle, succeeded=True, cacheToDisc=False)
    return 'programMenu'


def dispatch(query_string='', handle=-1, base_url='plugin://service.scraper.kanso/'):
    params = dict(urllib.parse.parse_qsl(str(query_string or '').lstrip('?')))
    action = params.get('action')

    if not action and isinstance(handle, int) and handle >= 0:
        return _render_program_menu(handle, base_url=base_url)

    if not action or action == 'openSettings':
        control.open_settings(control.ADDON_ID)
        return 'openSettings'

    if action == 'toggleAllTorrent':
        val = str(params.get('setting', 'true')).lower() == 'true'
        for name in sources_kanso.torrent_providers:
            control.set_setting(kanso._setting_key(name), val)
        control.bump_scraper_settings_epoch()
        control.notify(f"All Torrent Providers {'Enabled' if val else 'Disabled'}")
        return 'toggleAllTorrent'

    if action == 'toggleAllEmbeds':
        val = str(params.get('setting', 'true')).lower() == 'true'
        for name in sources_kanso.embed_providers:
            control.set_setting(kanso._setting_key(name), val)
        control.bump_scraper_settings_epoch()
        control.notify(f"All Embed Providers {'Enabled' if val else 'Disabled'}")
        return 'toggleAllEmbeds'

    if action == 'Defaults':
        control.reset_provider_defaults()
        control.bump_scraper_settings_epoch()
        control.notify('Kanso Scraper Providers Reset to Defaults')
        return 'Defaults'

    if action == 'clearCache':
        kanso.clear_caches()
        control.notify('Kanso Scraper Caches & Mirror Failures Cleared')
        return 'clearCache'

    if action == 'healthCheck':
        report = kanso.health_check()
        t_on = sum(1 for p in report['providers']['torrents'] if p['enabled'])
        e_on = sum(1 for p in report['providers']['embeds'] if p['enabled'])
        control.notify(f'Active: {t_on} Torrents, {e_on} Embeds')
        return 'healthCheck'

    return None


if __name__ == '__main__':
    base = sys.argv[0] if len(sys.argv) > 0 and sys.argv[0] else 'plugin://service.scraper.kanso/'
    try:
        plugin_handle = int(sys.argv[1]) if len(sys.argv) > 1 else -1
    except (ValueError, TypeError):
        plugin_handle = -1
    qs = sys.argv[2] if len(sys.argv) > 2 else ''
    dispatch(qs, handle=plugin_handle, base_url=base)
