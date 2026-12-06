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


def dispatch(query_string=''):
    params = dict(urllib.parse.parse_qsl(str(query_string or '').lstrip('?')))
    action = params.get('action')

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
    qs = sys.argv[2] if len(sys.argv) > 2 else ''
    dispatch(qs)
