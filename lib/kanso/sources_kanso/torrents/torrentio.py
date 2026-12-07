# -*- coding: utf-8 -*-
"""Standalone Torrentio Stremio JSON torrent scraper (IMDb-native, pack-capable, shared response cache)."""

import re
import threading
import time

from kanso.modules import control, domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_SEED_RE = re.compile(r'👤\s*(\d+)')
_SIZE_RE = re.compile(r'💾\s*([\d.,]+\s*[KMGT]?i?B)', re.I)

_RESPONSE_CACHE_LOCK = threading.Lock()
_RESPONSE_CACHE = {}  # url -> (expires_monotonic, raw_streams)
_INFLIGHT = {}  # url -> threading.Event
_CACHE_TTL_SECS = 30.0


def clear_response_cache():
    """Clear Torrentio's short-TTL shared response cache."""
    with _RESPONSE_CACHE_LOCK:
        _RESPONSE_CACHE.clear()
        _INFLIGHT.clear()


class Sources(TorrentScraperBase):
    provider_id = 'torrentio'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['torrentio']

    def __init__(self):
        self._BASE_URL = domains.get_domain('torrentio', self._DIRECT_URL).rstrip('/')

    def _fetch_streams_shared(self, url):
        """Deduplicate concurrent Umbrella `sources()` + `sources_packs()` fetches for the same URL."""
        now = time.monotonic()
        event = None
        is_owner = False

        with _RESPONSE_CACHE_LOCK:
            cached = _RESPONSE_CACHE.get(url)
            if cached and cached[0] > now:
                return list(cached[1])
            existing = _INFLIGHT.get(url)
            if existing is not None:
                event = existing
            else:
                event = threading.Event()
                _INFLIGHT[url] = event
                is_owner = True

        if not is_owner:
            event.wait(timeout=9.0)
            with _RESPONSE_CACHE_LOCK:
                cached = _RESPONSE_CACHE.get(url)
                if cached and cached[0] > time.monotonic():
                    return list(cached[1])
            return []

        streams = []
        try:
            resp = http.get(url, timeout=8.0)
            if resp and resp.ok:
                data = resp.json(default={})
                raw_streams = data.get('streams') or []
                if isinstance(raw_streams, list):
                    streams = raw_streams
        finally:
            with _RESPONSE_CACHE_LOCK:
                _RESPONSE_CACHE[url] = (time.monotonic() + _CACHE_TTL_SECS, list(streams))
                _INFLIGHT.pop(url, None)
                # Keep cache bounded
                if len(_RESPONSE_CACHE) > 64:
                    cutoff = time.monotonic()
                    stale = [k for k, v in _RESPONSE_CACHE.items() if v[0] <= cutoff]
                    for k in stale:
                        _RESPONSE_CACHE.pop(k, None)
            event.set()
        return streams

    def scrape(self, ctx, pack_mode=None):
        imdb_id = str(ctx.get('imdb_id') or '').strip()
        if not imdb_id or not imdb_id.startswith('tt'):
            return []
        providers = control.get_str_list('torrentio.config')
        prov_seg = f"providers={','.join(providers)}/" if providers else ''
        media_type = ctx.get('media_type', 'tv')
        if media_type == 'movie':
            url = f'{self._BASE_URL}/{prov_seg}stream/movie/{imdb_id}.json'
        else:
            season = ctx.get('season') or 1
            episode = ctx.get('episode') or 1
            url = f'{self._BASE_URL}/{prov_seg}stream/series/{imdb_id}:{int(season)}:{int(episode)}.json'

        streams = self._fetch_streams_shared(url)
        raw = []
        for s in streams:
            if not isinstance(s, dict):
                continue
            info_hash = s.get('infoHash') or ''
            title_block = str(s.get('title') or '')
            lines = [ln.strip() for ln in title_block.splitlines() if ln.strip()]
            first_line = lines[0] if lines else ''
            seed_m = _SEED_RE.search(title_block)
            size_m = _SIZE_RE.search(title_block)
            seeders = int(seed_m.group(1)) if seed_m else 0
            size_txt = size_m.group(1) if size_m else '0'
            built = self.build_raw_source('torrentio', first_line, info_hash, size_bytes=size_txt, seeders=seeders)
            if built:
                if len(lines) > 1:
                    built['lang_flags'] = ' '.join(lines[1:])
                if pack_mode in ('season', 'show'):
                    built['true_size'] = True
                raw.append(built)
        # Deduplicate by hash; CocoTorrentAdapter applies CocoScrapers title/pack/undesirables filtering for non-anime
        return self.dedupe_and_filter(raw, target_titles=[], min_score=0)


class source(CocoTorrentAdapter):
    priority = 1
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'torrentio'
