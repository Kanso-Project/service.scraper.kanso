# -*- coding: utf-8 -*-
"""Standalone nekoBT JSON API torrent scraper (24h media_id cache, 6s timeout, early exit on score >= 140)."""

import time

from kanso.modules import domains, http, source_utils
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_MEDIA_ID_CACHE = {}
_MEDIA_ID_TTL_SECS = 24 * 3600.0


def clear_media_id_cache():
    _MEDIA_ID_CACHE.clear()


class Sources(TorrentScraperBase):
    provider_id = 'nekobt'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['nekobt']

    def __init__(self):
        self._BASE_URL = domains.get_domain('nekobt', self._DIRECT_URL).rstrip('/')

    def _resolve_media_id(self, titles, cache_key=None, tvdb_id=None, rescrape=False):
        if cache_key and not rescrape:
            cached = _MEDIA_ID_CACHE.get(str(cache_key))
            if cached and cached[0] > time.monotonic():
                return cached[1]

        best_id = None
        best_score = 0
        for title in titles or []:
            resp = http.get(f'{self._BASE_URL}/media/search', params={'query': title, 'limit': 10}, timeout=6.0)
            if not resp or not resp.ok:
                continue
            payload = resp.json(default={})
            results = (payload.get('data') or {}).get('results') or []
            if tvdb_id and str(tvdb_id).isdigit():
                for media in results:
                    if str(media.get('tvdbId') or '') == str(int(tvdb_id)):
                        mid = media.get('id')
                        if cache_key and mid:
                            _MEDIA_ID_CACHE[str(cache_key)] = (time.monotonic() + _MEDIA_ID_TTL_SECS, mid)
                        return mid
            for media in results:
                cand_titles = [media.get('title') or ''] + list(media.get('synonyms') or [])
                score = max((source_utils.score_title_candidate(ct, titles) for ct in cand_titles if ct), default=0)
                if score >= 100 and score > best_score:
                    best_score = score
                    best_id = media.get('id')
            if best_id and best_score >= 140:
                break

        if best_id and cache_key:
            _MEDIA_ID_CACHE[str(cache_key)] = (time.monotonic() + _MEDIA_ID_TTL_SECS, best_id)
        return best_id

    def scrape(self, ctx, pack_mode=None):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        cache_key = ctx.get('mal_id') or ctx.get('tvdb_id') or ctx.get('imdb_id') or titles[0]
        media_id = self._resolve_media_id(titles, cache_key=cache_key, tvdb_id=ctx.get('tvdb_id'))
        if not media_id:
            return []
        resp = http.get(
            f'{self._BASE_URL}/torrents/search',
            params={'media_id': media_id, 'limit': 50, 'sort_by': 'seeders'},
            timeout=6.0,
        )
        if not resp or not resp.ok:
            return []
        payload = resp.json(default={})
        results = (payload.get('data') or {}).get('results') or []
        raw = []
        for item in results:
            title = item.get('title') or ''
            info_hash = item.get('infohash') or item.get('hash') or ''
            size_bytes = item.get('filesize') or item.get('size') or 0
            seeders = item.get('seeders') or 0
            built = self.build_raw_source('nekobt', title, info_hash, size_bytes=size_bytes, seeders=seeders)
            if built:
                raw.append(built)
        return self.dedupe_and_filter(raw, titles, min_score=40)


class source(CocoTorrentAdapter):
    priority = 4
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'nekobt'
