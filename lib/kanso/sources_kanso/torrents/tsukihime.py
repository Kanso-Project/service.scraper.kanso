# -*- coding: utf-8 -*-
"""Standalone TsukiHime (api.tsukihime.org) ID-indexed torrent scraper (anime-only, pack-capable)."""

import base64
import re

from kanso.modules import domains, http, id_bridge
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_HASH_RE = re.compile(r'^(?:[0-9a-fA-F]{40}|[A-Za-z2-7]{32})$')
_PAGE_SIZE = 100


def normalize_hash(value):
    """Return lowercase 40-char hex infohash, converting base32, or '' when invalid."""
    raw = str(value or '').strip()
    if not _HASH_RE.match(raw):
        return ''
    if len(raw) == 32:
        try:
            return base64.b32decode(raw.upper()).hex()
        except Exception:
            return ''
    return raw.lower()


class Sources(TorrentScraperBase):
    provider_id = 'tsukihime'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['tsukihime']

    def __init__(self):
        self._BASE_URL = domains.get_domain('tsukihime', self._DIRECT_URL).rstrip('/')

    def _api_get(self, path, params=None):
        resp = http.get(f'{self._BASE_URL}{path}', params=params, timeout=12.0)
        if not resp or not resp.ok:
            return None
        data = resp.json(default=None)
        return data if isinstance(data, dict) else None

    def _lookup_anime(self, ctx):
        ids = {
            'mal': ctx.get('mal_id'),
            'anilist': ctx.get('anilist_id') or ctx.get('al_id'),
            'anidb': ctx.get('anidb_id'),
        }
        if not any(str(v or '').isdigit() for v in ids.values()):
            resolved = id_bridge.resolve_anime_ids(
                imdb_id=ctx.get('imdb_id'),
                tvdb_id=ctx.get('tvdb_id'),
                tmdb_id=ctx.get('tmdb_id'),
            )
            if isinstance(resolved, dict):
                ids['mal'] = ids['mal'] or resolved.get('mal_id')
                ids['anilist'] = ids['anilist'] or resolved.get('anilist_id')
                ids['anidb'] = ids['anidb'] or resolved.get('anidb_id')

        for route in ('mal', 'anilist', 'anidb'):
            val = ids.get(route)
            if not str(val or '').isdigit():
                continue
            data = self._api_get(f'/v1/animes/{route}/{int(val)}')
            if data and data.get('id'):
                return {'id': int(data['id']), 'is_movie': int(data.get('is_movie') or 0)}
        return None

    def _fetch_episode(self, anime_id, episode):
        results = []
        for offset in (0, _PAGE_SIZE):
            data = self._api_get(
                f'/v1/animes/{anime_id}/episodes/{int(episode)}',
                params={'limit': _PAGE_SIZE, 'offset': offset},
            )
            if not data:
                break
            results.extend(data.get('results') or [])
            if int(data.get('total') or 0) <= offset + _PAGE_SIZE:
                break
        return results

    def _fetch_batches(self, anime_id):
        data = self._api_get(
            '/v1/torrents',
            params={'anime_id': anime_id, 'limit': _PAGE_SIZE, 'sort_by': 'totalsize', 'order': 'desc'},
        )
        results = (data or {}).get('results') or []
        return [r for r in results if r.get('episode_no') is None and int(r.get('filecount') or 0) != 1]

    def scrape(self, ctx, pack_mode=None):
        anime = self._lookup_anime(ctx)
        if not anime:
            return []
        anime_id = anime['id']
        media_type = ctx.get('media_type', 'tv')
        raw_items = []
        if media_type == 'movie':
            data = self._api_get('/v1/torrents', params={'anime_id': anime_id, 'limit': _PAGE_SIZE})
            raw_items = (data or {}).get('results') or []
        else:
            episode = ctx.get('episode') or 1
            if str(episode).isdigit():
                raw_items.extend(self._fetch_episode(anime_id, int(episode)))
            raw_items.extend(self._fetch_batches(anime_id))

        raw = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            info_hash = normalize_hash(item.get('btih'))
            if not info_hash:
                continue
            name = str(item.get('name') or '')
            size = int(item.get('totalsize') or 0)
            built = self.build_raw_source('tsukihime', name, info_hash, size_bytes=size, seeders=0)
            if built:
                built['date'] = int(item.get('source_date') or 0)
                if pack_mode in ('season', 'show'):
                    built['true_size'] = True
                raw.append(built)
        return self.dedupe_and_filter(raw, target_titles=[], min_score=0)


class source(CocoTorrentAdapter):
    priority = 3
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'tsukihime'
