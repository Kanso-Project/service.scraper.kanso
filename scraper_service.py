# -*- coding: utf-8 -*-
"""Kodi 21/22 hardened startup service for service.scraper.kanso.

Lives at the add-on root (outside lib/) so it never shadows another add-on's
`service.py` on sys.path when imported via `xbmc.python.module`.

- Runs one-time settings migration from plugin.video.kanso (when kanso_service is available).
- Keeps ZERO background HTTP threads/sockets active when `http.enabled` is false (default).
- Hot-starts/stops the optional local HTTP JSON API on `onSettingsChanged()` without restart.
- Bumps `kanso.scraper_settings_epoch` on `onSettingsChanged()` so plugin.video.kanso refreshes cache immediately.
"""

import os
import sys

_LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lib')
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from kanso.http_server import ScraperHTTPServer  # noqa: E402
from kanso.modules import control  # noqa: E402

try:
    import xbmc
except ImportError:
    xbmc = None


def _run_startup_migration():
    try:
        from kanso_service import migration
        if hasattr(migration, 'migrate_scraper_settings'):
            migration.migrate_scraper_settings()
    except Exception as e:
        control.log(f'Startup scraper settings migration skipped: {e}', level='debug')


class ScraperServiceController:
    """Manages optional local HTTP JSON API lifecycle cleanly."""

    def __init__(self):
        self._server = None
        self._cfg = (False, '127.0.0.1', 5124)

    def sync_http_server(self):
        enabled = control.get_bool('http.enabled', False)
        host = control.get_setting('http.host', '127.0.0.1') or '127.0.0.1'
        port = control.get_int('http.port', 5124) or 5124
        desired = (enabled, host, port)

        if desired == self._cfg and (not enabled or (self._server and self._server.running)):
            return

        if self._server is not None:
            self._server.stop()
            self._server = None

        self._cfg = desired
        if enabled:
            srv = ScraperHTTPServer(host=host, port=port)
            if srv.start():
                self._server = srv

    def stop(self):
        if self._server is not None:
            self._server.stop()
            self._server = None


def run_service():
    _run_startup_migration()
    controller = ScraperServiceController()
    controller.sync_http_server()

    if xbmc is None:
        return controller

    class _Monitor(xbmc.Monitor):
        def onSettingsChanged(self):
            control.bump_scraper_settings_epoch()
            controller.sync_http_server()

    monitor = _Monitor()
    try:
        while not monitor.abortRequested():
            if monitor.waitForAbort(5.0):
                break
    finally:
        controller.stop()
        del monitor
    return None


if __name__ == '__main__':
    run_service()
