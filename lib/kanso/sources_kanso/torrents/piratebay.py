# -*- coding: utf-8 -*-
"""Standalone PirateBay (apibay.org JSON API) torrent scraper."""

from kanso.modules import domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase


class Sources(TorrentScraperBase):
    provider_id = 'piratebay'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['piratebay']

    def __init__(self):
        self._BASE_URL = domains.get_domain('piratebay', self._DIRECT_URL).rstrip('/')

    def scrape(self, ctx, pack_mode=None):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        primary = titles[0]
        if ctx.get('media_type') == 'movie':
            q = primary
        elif pack_mode in ('season', 'show'):
            q = f'{primary} complete'
        else:
            s = ctx.get('season') or 1
            e = ctx.get('episode') or 1
            q = f'{primary} S{int(s):02d}E{int(e):02d}'

        resp = http.get(f'{self._BASE_URL}/q.php', params={'q': q, 'cat': '200'}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        rows = resp.json(default=[])
        if not isinstance(rows, list):
            return []
        raw = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            info_hash = str(row.get('info_hash') or '')
            if not info_hash or info_hash == '0' * 40:
                continue
            title = str(row.get('name') or '')
            size_bytes = int(row.get('size') or 0) if str(row.get('size') or '').isdigit() else 0
            seeders = int(row.get('seeders') or 0) if str(row.get('seeders') or '').isdigit() else 0
            built = self.build_raw_source('piratebay', title, info_hash, size_bytes=size_bytes, seeders=seeders)
            if built:
                raw.append(built)
        return self.dedupe_and_filter(raw, titles)


class source(CocoTorrentAdapter):
    priority = 6
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'piratebay'
