# -*- coding: utf-8 -*-
"""Cross-ID & Query Normalizer bridging Kanso (MAL-centric) and CocoScrapers (IMDb/TVDB-centric) callers.

- Read-only SQLite URI (?mode=ro) access to mappings.db (`anime` + `anime_aliases`) when available locally.
- Live API fallback via AniZip (`api.ani.zip/mappings`) and AniList GraphQL when DB is absent or lacks IDs.
- Lazy MALSync API lookup with 4s timeout, 24h positive cache, and 10m failure cooldown.
"""

import os
import sqlite3
import time

from kanso.modules import control, http, source_utils

_MALSYNC_BASE = 'https://api.malsync.moe/mal/anime/'
_ANIZIP_BASE = 'https://api.ani.zip/mappings'
_ANILIST_GQL_URL = 'https://graphql.anilist.co'
_MALSYNC_TIMEOUT = 4.0
_API_TIMEOUT = 4.0
_MALSYNC_CACHE = {}
_MALSYNC_CACHE_TTL = 24 * 3600.0
_MALSYNC_COOLDOWN_UNTIL = 0.0
_MALSYNC_COOLDOWN_SECS = 600.0

_ID_RESOLVE_CACHE = {}
_ID_RESOLVE_TTL = 24 * 3600.0
_ANIZIP_COOLDOWN_UNTIL = 0.0
_ANILIST_COOLDOWN_UNTIL = 0.0
_API_COOLDOWN_SECS = 600.0

_MAPPINGS_DB_PATH_OVERRIDE = None
_INT_ID_COLS = frozenset({'mal_id', 'thetvdb_id', 'themoviedb_id', 'anilist_id', 'anidb_id', 'kitsu_id', 'simkl_id', 'trakt_id'})
_ALLOWED_LOOKUP_COLS = _INT_ID_COLS | frozenset({'imdb_id'})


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


def _coerce_pos_int(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if val > 0 else None
    s = str(val).strip()
    return int(s) if s.isdigit() and int(s) > 0 else None


def lookup_mapping(
    imdb_id=None,
    tvdb_id=None,
    mal_id=None,
    tmdb_id=None,
    anilist_id=None,
    anidb_id=None,
    kitsu_id=None,
):
    """Read-only lookup across Kanso's mappings.db `anime` (+ `anime_aliases`) tables."""
    db_path = _find_mappings_db()
    if not db_path:
        return {}
    probes = []
    for col, raw in (
        ('mal_id', mal_id),
        ('anilist_id', anilist_id),
        ('anidb_id', anidb_id),
        ('kitsu_id', kitsu_id),
        ('imdb_id', imdb_id),
        ('thetvdb_id', tvdb_id),
        ('themoviedb_id', tmdb_id),
    ):
        if not raw or col not in _ALLOWED_LOOKUP_COLS:
            continue
        if col in _INT_ID_COLS:
            iv = _coerce_pos_int(raw)
            if iv is not None:
                probes.append((col, iv))
        else:
            sv = str(raw).strip()
            if sv:
                probes.append((col, sv))
    if not probes:
        return {}

    conn = None
    try:
        uri = f'file:{db_path}?mode=ro'
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        table_name = 'anime' if 'anime' in tables else ('mappings' if 'mappings' in tables else None)
        if not table_name:
            return {}
        table_cols = {
            r[1] for r in conn.execute(f'PRAGMA table_info({table_name})').fetchall()
        }
        order_sql = ' ORDER BY mal_id ASC' if 'mal_id' in table_cols else ''
        row = None
        for col, val in probes:
            if col not in table_cols:
                continue
            row = conn.execute(
                f'SELECT * FROM {table_name} WHERE {col} = ?{order_sql} LIMIT 1',
                (val,),
            ).fetchone()
            if row:
                break
        if not row:
            return {}
        out = dict(row)
        mid = _coerce_pos_int(out.get('mal_id'))
        if mid and 'anime_aliases' in tables:
            try:
                arows = conn.execute(
                    'SELECT title FROM anime_aliases WHERE mal_id = ? ORDER BY LENGTH(title), title LIMIT 8',
                    (mid,),
                ).fetchall()
                aliases = [str(a[0]).strip() for a in arows if a and a[0]]
                if aliases:
                    out['aliases'] = aliases
            except Exception:
                pass
        return out
    except Exception:
        return {}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _fetch_anizip_ids(params):
    """Query api.ani.zip/mappings with 4s timeout and 10m failure cooldown."""
    global _ANIZIP_COOLDOWN_UNTIL
    now = time.monotonic()
    if not params or now < _ANIZIP_COOLDOWN_UNTIL:
        return {}
    resp = http.get(_ANIZIP_BASE, params=params, timeout=_API_TIMEOUT)
    if not resp or not resp.ok:
        _ANIZIP_COOLDOWN_UNTIL = time.monotonic() + _API_COOLDOWN_SECS
        return {}
    data = resp.json(default={})
    m = data.get('mappings') if isinstance(data, dict) else None
    if not isinstance(m, dict):
        return {}
    out = {}
    for src_k, dst_k in (
        ('mal_id', 'mal_id'),
        ('anilist_id', 'anilist_id'),
        ('anidb_id', 'anidb_id'),
        ('kitsu_id', 'kitsu_id'),
        ('thetvdb_id', 'thetvdb_id'),
        ('themoviedb_id', 'themoviedb_id'),
        ('simkl_id', 'simkl_id'),
    ):
        iv = _coerce_pos_int(m.get(src_k))
        if iv is not None:
            out[dst_k] = iv
    if m.get('imdb_id'):
        out['imdb_id'] = str(m['imdb_id']).strip()
    return out


def _fetch_anilist_id_by_mal(mal_id):
    """Resolve anilist_id from mal_id via AniList GraphQL with 10m failure cooldown."""
    global _ANILIST_COOLDOWN_UNTIL
    mid = _coerce_pos_int(mal_id)
    now = time.monotonic()
    if not mid or now < _ANILIST_COOLDOWN_UNTIL:
        return None
    query = 'query ($idMal: Int) { Media(idMal: $idMal, type: ANIME) { id } }'
    resp = http.post(
        _ANILIST_GQL_URL,
        json_data={'query': query, 'variables': {'idMal': mid}},
        timeout=_API_TIMEOUT,
    )
    if not resp or not resp.ok:
        _ANILIST_COOLDOWN_UNTIL = time.monotonic() + _API_COOLDOWN_SECS
        return None
    data = resp.json(default={})
    media_id = ((data.get('data') or {}).get('Media') or {}).get('id') if isinstance(data, dict) else None
    return _coerce_pos_int(media_id)


def resolve_anime_ids(
    mal_id=None,
    imdb_id=None,
    tvdb_id=None,
    tmdb_id=None,
    anilist_id=None,
    anidb_id=None,
    kitsu_id=None,
    fetch_remote=True,
):
    """Resolve cross-platform anime IDs from RO mappings.db first, with live AniZip/AniList API fallback."""
    out = {}
    for k, v in (
        ('mal_id', _coerce_pos_int(mal_id)),
        ('anilist_id', _coerce_pos_int(anilist_id)),
        ('anidb_id', _coerce_pos_int(anidb_id)),
        ('kitsu_id', _coerce_pos_int(kitsu_id)),
        ('thetvdb_id', _coerce_pos_int(tvdb_id)),
        ('themoviedb_id', _coerce_pos_int(tmdb_id)),
        ('imdb_id', str(imdb_id).strip() if imdb_id else None),
    ):
        if v:
            out[k] = v

    # 1. Offline mappings.db lookup
    db_row = lookup_mapping(
        mal_id=out.get('mal_id'),
        anilist_id=out.get('anilist_id'),
        anidb_id=out.get('anidb_id'),
        kitsu_id=out.get('kitsu_id'),
        imdb_id=out.get('imdb_id'),
        tvdb_id=out.get('thetvdb_id'),
        tmdb_id=out.get('themoviedb_id'),
    )
    if db_row:
        for k in ('mal_id', 'anilist_id', 'anidb_id', 'kitsu_id', 'thetvdb_id', 'themoviedb_id', 'simkl_id'):
            iv = _coerce_pos_int(db_row.get(k))
            if iv and not out.get(k):
                out[k] = iv
        if db_row.get('imdb_id') and not out.get('imdb_id'):
            out['imdb_id'] = str(db_row['imdb_id']).strip()
        if db_row.get('aliases'):
            out['aliases'] = list(db_row['aliases'])

    # Already satisfied offline?
    if out.get('mal_id') and out.get('anilist_id') and out.get('anidb_id'):
        return out
    if not fetch_remote or not out:
        return out

    # 2. Check 24h in-memory cache before live API fallback
    cache_key = (
        out.get('mal_id'),
        out.get('anilist_id'),
        out.get('anidb_id'),
        out.get('imdb_id'),
        out.get('thetvdb_id'),
        out.get('themoviedb_id'),
    )
    now = time.monotonic()
    cached = _ID_RESOLVE_CACHE.get(cache_key)
    if cached and cached[0] > now:
        merged = dict(out)
        for k, v in cached[1].items():
            if v and not merged.get(k):
                merged[k] = v
        return merged

    # 3. Live API fallback: AniZip first, then AniList GraphQL for anilist_id
    api_params = None
    for pk in ('mal_id', 'anilist_id', 'anidb_id', 'imdb_id', 'thetvdb_id', 'themoviedb_id'):
        if out.get(pk):
            api_params = {pk: out[pk]}
            break
    api_ids = _fetch_anizip_ids(api_params) if api_params else {}
    for k, v in api_ids.items():
        if v and not out.get(k):
            out[k] = v
    if out.get('mal_id') and not out.get('anilist_id'):
        al_id = _fetch_anilist_id_by_mal(out['mal_id'])
        if al_id:
            out['anilist_id'] = al_id
            api_ids['anilist_id'] = al_id

    if api_ids:
        _ID_RESOLVE_CACHE[cache_key] = (time.monotonic() + _ID_RESOLVE_TTL, api_ids)
    return out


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
    global _MALSYNC_COOLDOWN_UNTIL, _ANIZIP_COOLDOWN_UNTIL, _ANILIST_COOLDOWN_UNTIL
    _MALSYNC_CACHE.clear()
    _ID_RESOLVE_CACHE.clear()
    _MALSYNC_COOLDOWN_UNTIL = 0.0
    _ANIZIP_COOLDOWN_UNTIL = 0.0
    _ANILIST_COOLDOWN_UNTIL = 0.0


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
    tmdb_id = str(d.get('tmdb') or d.get('tmdb_id') or '').strip()
    mal_id = d.get('mal_id')
    anilist_id = d.get('anilist_id') or d.get('al_id')
    anidb_id = d.get('anidb_id')
    kitsu_id = d.get('kitsu_id')
    season = d.get('season')
    episode = d.get('episode')
    year = str(d.get('year') or '').strip()
    premiered = str(d.get('premiered') or d.get('airdate') or '').strip()

    db_available = has_mappings_db()
    mapping = {}
    if db_available and (mal_id or imdb_id or tvdb_id or tmdb_id or anilist_id or anidb_id):
        mapping = lookup_mapping(
            mal_id=mal_id or None,
            imdb_id=imdb_id or None,
            tvdb_id=tvdb_id or None,
            tmdb_id=tmdb_id or None,
            anilist_id=anilist_id or None,
            anidb_id=anidb_id or None,
        )
        if mapping:
            if not mal_id and mapping.get('mal_id'):
                mal_id = mapping.get('mal_id')
            if not imdb_id and mapping.get('imdb_id'):
                imdb_id = str(mapping['imdb_id'])
            if not tvdb_id and mapping.get('thetvdb_id'):
                tvdb_id = str(mapping['thetvdb_id'])
            if not tmdb_id and mapping.get('themoviedb_id'):
                tmdb_id = str(mapping['themoviedb_id'])
            if not anilist_id and mapping.get('anilist_id'):
                anilist_id = mapping.get('anilist_id')
            if not anidb_id and mapping.get('anidb_id'):
                anidb_id = mapping.get('anidb_id')
            if not kitsu_id and mapping.get('kitsu_id'):
                kitsu_id = mapping.get('kitsu_id')
            for db_alias in (mapping.get('aliases') or ()):
                al_s = str(db_alias or '').strip()
                if al_s and al_s.lower() not in seen:
                    seen.add(al_s.lower())
                    aliases.append(al_s)
                    raw_titles.append(al_s)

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
        'tmdb_id': tmdb_id,
        'mal_id': mal_id,
        'anilist_id': anilist_id,
        'anidb_id': anidb_id,
        'kitsu_id': kitsu_id,
        'is_anime': is_anime,
        'has_mappings_db': db_available,
        'status': str(d.get('status') or 'FINISHED'),
        'part': d.get('part'),
        'absolute_episode': d.get('absolute_episode'),
        'episode_title': str(d.get('title') or '') if is_tv else '',
    }
