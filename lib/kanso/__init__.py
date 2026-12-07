# -*- coding: utf-8 -*-
"""kanso — Standalone Kanso Torrent & Embed Scraper Library (CocoScrapers + External API).

Supports:
  1. CocoScrapers / Umbrella external provider contract:
       import kanso
       providers = kanso.sources()                 # enabled torrents (+ embeds if passthrough enabled)
       all_provs = kanso.sources(ret_all=True)     # all providers
       embed_provs = kanso.sources(specified_folders=['embeds'])
       pack_provs = kanso.pack_sources()
  2. Native Kanso & external program API:
       kanso.scrape_torrents(title='Frieren', episode=1, season=1, imdb='tt22248376')
       kanso.scrape_embeds(title='Frieren', episode=1, mal_id=52991)
       kanso.scrape_all(...)
       kanso.list_providers()
       kanso.clear_caches()
       kanso.health_check()
"""

from concurrent.futures import ThreadPoolExecutor
import importlib
import os
import sys

from kanso import sources_kanso
from kanso.modules import control, domains, extractors, id_bridge

__version__ = '1.2.0'
sourceFolder = 'sources_kanso'


def _ensure_kodi_dep_paths():
    """Append Kodi's script.module.beautifulsoup4/lib to sys.path when loaded by a host add-on (e.g. Umbrella)."""
    if not control.IN_KODI:
        return
    try:
        bs4_lib = control.translate_path('special://home/addons/script.module.beautifulsoup4/lib')
        if bs4_lib and os.path.isdir(bs4_lib) and bs4_lib not in sys.path:
            sys.path.append(bs4_lib)
    except Exception:
        pass


_ensure_kodi_dep_paths()


def _setting_key(module_name):
    mapped = sources_kanso.SETTING_KEY_MAP.get(module_name, module_name)
    return f'provider.{mapped}'


def enabledCheck(module_name):
    """CocoScrapers-compatible enabled check for a provider module name."""
    try:
        return control.get_bool(_setting_key(module_name), default=False)
    except Exception:
        return False


def _load_provider_module(folder, module_name):
    return importlib.import_module(f'kanso.{sourceFolder}.{folder}.{module_name}')


def sources(specified_folders=None, ret_all=False):
    """Return [(provider_name, source_class), ...] matching the CocoScrapers / Umbrella contract.

    By default (specified_folders=None):
      - Always includes enabled Torrent providers.
      - Only includes enabled Embed providers when `embed.umbrella_direct_passthrough` is enabled
        (or when `specified_folders` explicitly includes `'embeds'`).
    """
    if specified_folders is not None:
        folders = list(specified_folders)
    else:
        folders = ['torrents']
        if control.get_bool('embed.umbrella_direct_passthrough', False):
            folders.append('embeds')

    source_dict = []
    for folder in folders:
        names = sources_kanso.total_providers.get(folder, ())
        for module_name in names:
            if not ret_all and not enabledCheck(module_name):
                continue
            try:
                mod = _load_provider_module(folder, module_name)
                cls = getattr(mod, 'source', None)
                if cls is not None:
                    if hasattr(cls, 'clear_all'):
                        cls.clear_all()
                    source_dict.append((module_name, cls))
            except Exception as e:
                control.log(f'Error loading provider {folder}.{module_name}: {e}', level='warning')
    return source_dict


def pack_sources(sourceSubFolder='torrents'):
    """Return list of pack-capable provider names (CocoScrapers API)."""
    out = []
    for module_name in sources_kanso.total_providers.get(sourceSubFolder, ()):
        try:
            mod = _load_provider_module(sourceSubFolder, module_name)
            cls = getattr(mod, 'source', None)
            if cls is not None and getattr(cls, 'pack_capable', False):
                out.append(module_name)
        except Exception:
            pass
    return out


def list_providers():
    """Return structured metadata for all torrent & embed providers."""
    return {
        'torrents': [
            {
                'id': name,
                'setting_key': _setting_key(name),
                'enabled': enabledCheck(name),
                'tripped': domains.circuit_breaker.is_tripped(name),
            }
            for name in sources_kanso.torrent_providers
        ],
        'embeds': [
            {
                'id': name,
                'setting_key': _setting_key(name),
                'enabled': enabledCheck(name),
                'tripped': domains.circuit_breaker.is_tripped(name),
            }
            for name in sources_kanso.embed_providers
        ],
    }


def _build_ctx(title='', episode=None, season=None, year='', imdb='', tvdb='', mal_id=None, media_type=None, aliases=None, anime_mode=True):
    is_movie = (media_type == 'movie') or (media_type is None and episode is None)
    data = {
        'title': title,
        'year': year,
        'imdb': imdb,
        'tvdb': tvdb,
        'mal_id': mal_id,
        'aliases': list(aliases or []),
    }
    if not is_movie:
        data['tvshowtitle'] = title
        data['season'] = season if season is not None else 1
        data['episode'] = episode if episode is not None else 1
    return id_bridge.normalize_coco_data(data, anime_mode=anime_mode)


def scrape_torrents(
    title='',
    episode=None,
    season=None,
    year='',
    imdb='',
    tvdb='',
    mal_id=None,
    media_type=None,
    aliases=None,
    providers=None,
    pack_mode=None,
    max_workers=6,
):
    """Run enabled (or explicitly selected) Kanso torrent providers in parallel and return deduplicated raw candidates."""
    ctx = _build_ctx(
        title=title, episode=episode, season=season, year=year,
        imdb=imdb, tvdb=tvdb, mal_id=mal_id, media_type=media_type, aliases=aliases,
    )
    selected = list(providers) if providers else [p for p in sources_kanso.torrent_providers if enabledCheck(p)]

    def _run_one(name):
        if domains.circuit_breaker.is_tripped(name):
            return []
        try:
            mod = _load_provider_module('torrents', name)
            items = mod.Sources().scrape(ctx, pack_mode=pack_mode) or []
            if items:
                domains.circuit_breaker.record_success(name)
            return items
        except Exception as e:
            domains.circuit_breaker.record_failure(name)
            control.log(f'Torrent provider {name} error: {e}', level='warning')
            return []

    all_items = []
    if selected:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(selected))) as pool:
            for res in pool.map(_run_one, selected):
                all_items.extend(res)

    seen = set()
    deduped = []
    for item in all_items:
        h = str(item.get('hash') or '').lower()
        if h and h not in seen:
            seen.add(h)
            deduped.append(item)
    deduped.sort(key=lambda x: (x.get('title_score', 0), x.get('seeders', 0)), reverse=True)
    return deduped


def scrape_embeds(
    title='',
    episode=1,
    season=1,
    year='',
    imdb='',
    tvdb='',
    mal_id=None,
    media_type='tv',
    aliases=None,
    providers=None,
    max_workers=5,
):
    """Run enabled (or explicitly selected) Kanso embed providers in parallel and return normalized embed candidates."""
    ctx = _build_ctx(
        title=title, episode=episode, season=season, year=year,
        imdb=imdb, tvdb=tvdb, mal_id=mal_id, media_type=media_type, aliases=aliases,
    )
    selected = list(providers) if providers else [p for p in sources_kanso.embed_providers if enabledCheck(p)]

    def _run_one(name):
        if domains.circuit_breaker.is_tripped(name):
            return []
        try:
            mod = _load_provider_module('embeds', name)
            items = mod.Sources().scrape(ctx) or []
            if items:
                domains.circuit_breaker.record_success(name)
            return items
        except Exception as e:
            domains.circuit_breaker.record_failure(name)
            control.log(f'Embed provider {name} error: {e}', level='warning')
            return []

    out = []
    if selected:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(selected))) as pool:
            for res in pool.map(_run_one, selected):
                out.extend(res)
    return out


def scrape_all(**kwargs):
    """Convenience helper returning {'torrents': [...], 'embeds': [...]}."""
    return {
        'torrents': scrape_torrents(**kwargs),
        'embeds': scrape_embeds(**kwargs),
    }


def resolve_embed(embed_url, referer=None):
    """Resolve a MegaCloud or MegaPlay embed URL directly into playable stream metadata."""
    res = extractors.extract_megacloud_sources(embed_url, referer=referer)
    if res:
        return res
    return extractors.extract_megaplay_sources(embed_url, referer=referer)


def clear_caches():
    """Clear all scraper negative caches, domain cooldowns, MALSync cooldown, nekoBT cache, and circuit breakers."""
    domains.clear_mirror_failures()
    domains.circuit_breaker.reset()
    extractors.clear_dead_megaplay_cache()
    id_bridge.clear_malsync_cache()
    try:
        from kanso.sources_kanso.torrents import nekobt
        nekobt.clear_media_id_cache()
    except Exception:
        pass
    try:
        from kanso.sources_kanso.torrents import torrentio
        torrentio.clear_response_cache()
    except Exception:
        pass
    return True


def health_check():
    """Return structured health snapshot of providers and circuit breakers."""
    return {
        'addon_id': control.ADDON_ID,
        'version': __version__,
        'in_kodi': control.IN_KODI,
        'providers': list_providers(),
        'circuit_breaker': domains.circuit_breaker.snapshot(),
    }
