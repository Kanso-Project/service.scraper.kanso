# -*- coding: utf-8 -*-
"""Cross-ID & Query Normalizer bridging Kanso (MAL-centric) and CocoScrapers (IMDb/TVDB-centric) callers.

- Read-only SQLite URI (?mode=ro) access to mappings.db when available locally.
- Lazy MALSync API lookup with 4s timeout, 24h positive cache, and 10m failure cooldown.
"""

import os
import sqlite3
import time

from kanso.modules import control, http, source_utils

_MALSYNC_BASE = 'https://api.malsync.moe/mal/anime/'
_MALSYNC_TIMEOUT = 4.0
_MALSYNC_CACHE = {}
_MALSYNC_CACHE_TTL = 24 * 3600.0
_MALSYNC_COOLDOWN_UNTIL = 0.0
_MALSYNC_COOLDOWN_SECS = 600.0

_MAPPINGS_DB_PATH_OVERRIDE = None


def set_mappings_db_path(path=None):
    """Optionally point id_bridge at an explicit mappings.db path (read-only URI)."""
    global _MAPPINGS_DB_PATH_OVERRIDE
    _MAPPINGS_DB_PATH_OVERRIDE = path


def _find_mappings_db():
    if _MAPPINGS_DB_PATH_OVERRIDE and os.path.isfile(_MAPPINGS_DB_PATH_OVERRIDE):
        return _MAPPINGS_DB_PATH_OVERRIDE
    candidates = [
        control.translate_path('special://profile/addon_data/plugin.video.kanso/mappings.db'),
        control.translate_path('special://home/addons/database.anime.kanso/mappings.db'),
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def has_mappings_db():
    """Return True when a local read-only Kanso mappings.db is available on disk."""
    return bool(_find_mappings_db())


def lookup_mapping(imdb_id=None, tvdb_id=None, mal_id=None):
    """Read-only lookup across Kanso's mappings.db (returns dict or {})."""
    db_path = _find_mappings_db()
    if not db_path:
        return {}
    col, val = None, None
    if mal_id:
        col, val = 'mal_id', str(mal_id)
    elif imdb_id:
        col, val = 'imdb_id', str(imdb_id)
    elif tvdb_id:
        col, val = 'thetvdb_id', str(tvdb_id)
    if not col:
        return {}
    conn = None
    try:
        uri = f'file:{db_path}?mode=ro'
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        row = conn.execute(f'SELECT * FROM mappings WHERE {col} = ? LIMIT 1', (val,)).fetchone()
        return dict(row) if row else {}
    except Exception:
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def malsync_get_title(mal_id, site='Zoro'):
    """Lazy MALSync lookup with 4s timeout, 24h positive cache, and 10-min failure cooldown."""
    global _MALSYNC_COOLDOWN_UNTIL
    if mal_id is None:
        return None
    now = time.monotonic()
    key = (str(mal_id), str(site))
    cached = _MALSYNC_CACHE.get(key)
    if cached and cached[0] > now:
        return cached[1]
    if now < _MALSYNC_COOLDOWN_UNTIL:
        return None

    resp = http.get(f'{_MALSYNC_BASE}{mal_id}', timeout=_MALSYNC_TIMEOUT)
    if not resp or not resp.ok:
        _MALSYNC_COOLDOWN_UNTIL = time.monotonic() + _MALSYNC_COOLDOWN_SECS
        return None
    data = resp.json(default={})
    sites = data.get('Sites', {}) if isinstance(data, dict) else {}
    site_map = sites.get(site, {}) if isinstance(sites, dict) else {}
    title = None
    if isinstance(site_map, dict) and site_map:
        first = next(iter(site_map.values()), {})
        if isinstance(first, dict):
            title = first.get('title')
    _MALSYNC_CACHE[key] = (time.monotonic() + _MALSYNC_CACHE_TTL, title)
    return title


def clear_malsync_cache():
    global _MALSYNC_COOLDOWN_UNTIL
    _MALSYNC_CACHE.clear()
    _MALSYNC_COOLDOWN_UNTIL = 0.0


def normalize_coco_data(data, anime_mode=None):
    """Normalize a CocoScrapers/Umbrella `data` dict into a unified Kanso query context.

    When `anime_mode` is None (CocoScrapers/Umbrella callers), `is_anime` is automatically
    inferred from `mal_id` (explicit or resolved via read-only `mappings.db`).
    Sequel colon-prefix alias expansion is restricted strictly to anime TV queries so
    non-anime movies (e.g. 'Spider-Man: Brand New Day') are never broadened to 'Spider-Man'.
    """
    d = dict(data or {})
    is_tv = bool(d.get('tvshowtitle'))
    primary_title = str(d.get('tvshowtitle') if is_tv else d.get('title') or '').strip()
    aliases = []
    raw_aliases = d.get('aliases') or []
    if isinstance(raw_aliases, str):
        try:
            import ast
            raw_aliases = ast.literal_eval(raw_aliases)
        except Exception:
            raw_aliases = [raw_aliases]
    for a in raw_aliases:
        if isinstance(a, dict) and a.get('title'):
            aliases.append(str(a['title']).strip())
        elif isinstance(a, str) and a.strip():
            aliases.append(a.strip())

    raw_titles = []
    seen = set()
    for t in [primary_title] + aliases:
        if t and t.lower() not in seen:
            seen.add(t.lower())
            raw_titles.append(t)

    imdb_id = str(d.get('imdb') or '').strip()
    tvdb_id = str(d.get('tvdb') or '').strip()
    mal_id = d.get('mal_id')
    season = d.get('season')
    episode = d.get('episode')
    year = str(d.get('year') or '').strip()
    premiered = str(d.get('premiered') or d.get('airdate') or '').strip()

    db_available = has_mappings_db()
    mapping = {}
    if not mal_id and (imdb_id or tvdb_id):
        mapping = lookup_mapping(imdb_id=imdb_id or None, tvdb_id=tvdb_id or None)
        if mapping:
            mal_id = mapping.get('mal_id')
            if not imdb_id and mapping.get('imdb_id'):
                imdb_id = str(mapping['imdb_id'])
            if not tvdb_id and mapping.get('thetvdb_id'):
                tvdb_id = str(mapping['thetvdb_id'])

    is_anime = bool(anime_mode) if anime_mode is not None else bool(mal_id)
    if is_anime and is_tv:
        expanded = source_utils.expand_sequel_season_aliases(raw_titles, season=season)
    else:
        expanded = list(raw_titles)

    total_seasons = d.get('total_seasons')
    return {
        'title': primary_title,
        'titles': expanded,
        'raw_titles': raw_titles,
        'aliases': aliases,
        'query': '|'.join(f'({t})' for t in expanded) if expanded else primary_title,
        'media_type': 'tv' if is_tv else 'movie',
        'season': int(season) if season is not None and str(season).isdigit() else None,
        'episode': int(episode) if episode is not None and str(episode).isdigit() else (1 if not is_tv else None),
        'total_seasons': int(total_seasons) if total_seasons is not None and str(total_seasons).isdigit() else None,
        'year': year,
        'airdate': premiered,
        'imdb_id': imdb_id,
        'tvdb_id': tvdb_id,
        'mal_id': mal_id,
        'is_anime': is_anime,
        'has_mappings_db': db_available,
        'status': str(d.get('status') or 'FINISHED'),
        'part': d.get('part'),
        'absolute_episode': d.get('absolute_episode'),
        'episode_title': str(d.get('title') or '') if is_tv else '',
    }
