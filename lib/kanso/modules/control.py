# -*- coding: utf-8 -*-
"""Kodi-optional settings, logging, window-property, and abort facade for service.scraper.kanso.

Works seamlessly both inside Kodi 20/21/22 (via xbmc/xbmcaddon/xbmcgui) and in bare Python
environments (CLI, external scripts, unit tests) with zero xbmc* modules installed.
"""

import json
import os
import threading
import time

ADDON_ID = 'service.scraper.kanso'
ADDON_NAME = 'Kanso Scrapers'

try:
    import xbmc
    import xbmcaddon
    import xbmcgui
    import xbmcvfs
    IN_KODI = True
except ImportError:
    xbmc = None
    xbmcaddon = None
    xbmcgui = None
    xbmcvfs = None
    IN_KODI = False

# Canonical default values matching resources/settings.xml
DEFAULT_SETTINGS = {
    'provider.nyaa': 'true',
    'provider.nyaaalt': 'false',
    'provider.animetosho': 'true',
    'provider.animetoshoalt': 'false',
    'animetosho.paging': '1',
    'provider.nekobt': 'false',
    'provider.seadex': 'true',
    'provider.tsukihime': 'true',
    'provider.torrentio': 'true',
    'torrentio.config': (
        'yts,eztv,rarbg,1337x,thepiratebay,kickasstorrents,torrentgalaxy,magnetdl,'
        'horriblesubs,nyaasi,tokyotosho,anidex,rutor,rutracker,comando,bludv,'
        'torrent9,mejortorrent,wolfmax4k,cinecalidad'
    ),
    'provider.bitsearch': 'true',
    'provider.piratebay': 'true',
    'embed.config': (
        'ayame,doodstream,filelions,filemoon,hd-1,hd-2,hd-3,iga,kwik,megacloud,'
        'megaf,moonf,mp4upload,mp4u,mycloud,noads,noadsalt,ryu,swish,streamtape,'
        'streamwish,t-cloud,vidcdn,vidhide,vidplay,vidsrc,vidstream,volt,yourupload,zto'
    ),
    'provider.anikoto': 'true',
    'provider.animepahe': 'false',
    'provider.animepahealt': 'false',
    'provider.gogo': 'false',
    'provider.gogoalt': 'false',
    'provider.hianime': 'true',
    'provider.watchnixtoons2': 'true',
    'embed.umbrella_direct_passthrough': 'false',
    'filter.non_anime.strict': 'true',
    'filter.undesirables': 'true',
    'filter.foreign.single.audio': 'true',
    'filter.skip_anime_providers_for_non_anime': 'true',
    'http.enabled': 'false',
    'http.host': '127.0.0.1',
    'http.port': '5124',
    'debug.enabled': 'false',
    'scraper.migrated_from_plugin_v1': 'false',
}

_OVERRIDE_LOCK = threading.RLock()
_SETTINGS_OVERRIDES = {}
_MEM_PROPS = {}
_STOP_EVENT = threading.Event()


def set_setting_overrides(overrides=None):
    """Set or clear in-memory setting overrides (for bare-Python callers & tests)."""
    with _OVERRIDE_LOCK:
        _SETTINGS_OVERRIDES.clear()
        if overrides:
            for k, v in overrides.items():
                if isinstance(v, bool):
                    _SETTINGS_OVERRIDES[str(k)] = 'true' if v else 'false'
                else:
                    _SETTINGS_OVERRIDES[str(k)] = str(v)


def _kodi_addon():
    if not IN_KODI or xbmcaddon is None:
        return None
    try:
        return xbmcaddon.Addon(ADDON_ID)
    except Exception:
        return None


def get_setting(key, default=None):
    """Read a string setting with safe override -> Kodi -> canonical default fallback."""
    with _OVERRIDE_LOCK:
        if key in _SETTINGS_OVERRIDES:
            return _SETTINGS_OVERRIDES[key]
    addon = _kodi_addon()
    if addon is not None:
        try:
            val = addon.getSetting(key)
            del addon
            if val is not None and val != '':
                return str(val)
        except Exception:
            try:
                del addon
            except Exception:
                pass
    if default is not None:
        return str(default)
    return DEFAULT_SETTINGS.get(key, '')


def set_setting(key, value):
    """Write a setting to Kodi (when running inside Kodi) and/or in-memory overrides."""
    sval = ('true' if value else 'false') if isinstance(value, bool) else str(value if value is not None else '')
    addon = _kodi_addon()
    if addon is not None:
        try:
            addon.setSetting(key, sval)
            del addon
            return True
        except Exception:
            try:
                del addon
            except Exception:
                pass
    with _OVERRIDE_LOCK:
        _SETTINGS_OVERRIDES[key] = sval
    return True


def get_bool(key, default=None):
    raw = get_setting(key, default=None)
    if raw == '' and default is not None:
        return bool(default)
    return str(raw).strip().lower() in ('true', '1', 'yes', 'on')


def get_int(key, default=0):
    raw = get_setting(key, default=None)
    try:
        return int(float(raw))
    except (ValueError, TypeError):
        return int(default)


def get_str_list(key, default=None):
    raw = get_setting(key, default=None)
    if not raw:
        return list(default) if default is not None else []
    return [tok.strip() for tok in str(raw).split(',') if tok.strip()]


# CocoScrapers compatibility aliases
setting = get_setting
setSetting = set_setting


def get_prop(key, default=''):
    """Read a session property from Window(10000) or in-memory store."""
    if IN_KODI and xbmcgui is not None:
        try:
            win = xbmcgui.Window(10000)
            val = win.getProperty(str(key))
            del win
            return val if val else default
        except Exception:
            pass
    with _OVERRIDE_LOCK:
        return _MEM_PROPS.get(str(key), default)


def set_prop(key, value):
    """Write a session property (enforcing the 64 KB Kodi Window property ceiling)."""
    sval = str(value if value is not None else '')
    if len(sval.encode('utf-8', errors='replace')) > 65536:
        return False
    if IN_KODI and xbmcgui is not None:
        try:
            win = xbmcgui.Window(10000)
            win.setProperty(str(key), sval)
            del win
            return True
        except Exception:
            pass
    with _OVERRIDE_LOCK:
        _MEM_PROPS[str(key)] = sval
    return True


def clear_prop(key):
    if IN_KODI and xbmcgui is not None:
        try:
            win = xbmcgui.Window(10000)
            win.clearProperty(str(key))
            del win
        except Exception:
            pass
    with _OVERRIDE_LOCK:
        _MEM_PROPS.pop(str(key), None)


def abort_requested():
    if _STOP_EVENT.is_set():
        return True
    if IN_KODI and xbmc is not None:
        try:
            mon = xbmc.Monitor()
            aborted = bool(mon.abortRequested())
            del mon
            return aborted
        except Exception:
            pass
    return False


def wait_for_abort(seconds):
    """Non-blocking abort-aware sleep (never blocks Kodi shutdown)."""
    secs = max(0.0, float(seconds or 0.0))
    if IN_KODI and xbmc is not None:
        try:
            mon = xbmc.Monitor()
            res = bool(mon.waitForAbort(secs))
            del mon
            return res
        except Exception:
            pass
    return _STOP_EVENT.wait(timeout=secs)


def log(msg, level='info'):
    """Log cleanly to Kodi log (or stderr when debug enabled in bare Python)."""
    text = f'[ {ADDON_ID} ] {msg}'
    if IN_KODI and xbmc is not None:
        lvl_map = {
            'debug': getattr(xbmc, 'LOGDEBUG', 0),
            'info': getattr(xbmc, 'LOGINFO', 1),
            'warning': getattr(xbmc, 'LOGWARNING', 2),
            'error': getattr(xbmc, 'LOGERROR', 3),
        }
        try:
            xbmc.log(text, lvl_map.get(str(level).lower(), getattr(xbmc, 'LOGINFO', 1)))
            return
        except Exception:
            pass
    if level in ('warning', 'error') or get_bool('debug.enabled', False):
        try:
            import sys
            sys.stderr.write(f'{text}\n')
        except Exception:
            pass


def notify(message, title=ADDON_NAME, duration_ms=3000):
    if IN_KODI and xbmcgui is not None:
        try:
            dlg = xbmcgui.Dialog()
            dlg.notification(str(title or ADDON_NAME), str(message or ''), time=int(duration_ms))
            del dlg
        except Exception:
            pass


def open_settings(addon_id=ADDON_ID):
    if IN_KODI and xbmc is not None:
        try:
            xbmc.executebuiltin(f'Addon.OpenSettings({addon_id})')
        except Exception:
            pass


def translate_path(path):
    if IN_KODI and xbmcvfs is not None:
        try:
            return xbmcvfs.translatePath(str(path or ''))
        except Exception:
            pass
    return os.path.expanduser(str(path or ''))


def safe_json(text, default=None):
    if not text:
        return {} if default is None else default
    try:
        return json.loads(text)
    except Exception:
        return {} if default is None else default


def reset_provider_defaults():
    """Reset all torrent, embed, and filter settings to canonical defaults."""
    for key, val in DEFAULT_SETTINGS.items():
        if key.startswith(('provider.', 'animetosho.', 'torrentio.', 'embed.', 'filter.')):
            set_setting(key, val)
    return True


def bump_scraper_settings_epoch():
    """Notify plugin.video.kanso SettingsRouter that service.scraper.kanso settings changed."""
    cur = get_prop('kanso.scraper_settings_epoch', '0')
    try:
        nxt = str(int(cur) + 1)
    except ValueError:
        nxt = str(int(time.time()))
    set_prop('kanso.scraper_settings_epoch', nxt)
    return nxt
