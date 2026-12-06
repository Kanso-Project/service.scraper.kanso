# -*- coding: utf-8 -*-
"""Standalone Torrentio Stremio JSON torrent scraper (IMDb-native, ideal for Umbrella & Kanso)."""

import re

from kanso.modules import control, domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_SEED_RE = re.compile(r'👤\s*(\d+)')
_SIZE_RE = re.compile(r'💾\s*([\d.]+\s*[KMGT]?i?B)', re.I)


class Sources(TorrentScraperBase):
    provider_id = 'torrentio'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['torrentio']

    def __init__(self):
        self._BASE_URL = domains.get_domain('torrentio', self._DIRECT_URL).rstrip('/')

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

        resp = http.get(url, timeout=8.0)
        if not resp or not resp.ok:
            return []
        data = resp.json(default={})
        streams = data.get('streams') or []
        raw = []
        for s in streams:
            info_hash = s.get('infoHash') or ''
            title_block = str(s.get('title') or '')
            first_line = title_block.splitlines()[0].strip() if title_block else ''
            seed_m = _SEED_RE.search(title_block)
            size_m = _SIZE_RE.search(title_block)
            seeders = int(seed_m.group(1)) if seed_m else 0
            size_txt = size_m.group(1) if size_m else '0'
            built = self.build_raw_source('torrentio', first_line, info_hash, size_bytes=size_txt, seeders=seeders)
            if built:
                raw.append(built)
        # Torrentio is already IMDb+S+E scoped; dedupe without dropping multi-language titles
        return self.dedupe_and_filter(raw, target_titles=[], min_score=0)


class source(CocoTorrentAdapter):
    priority = 1
    pack_capable = False
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'torrentio'
