# -*- coding: utf-8 -*-
"""Standalone PirateBay (apibay.org JSON API) torrent scraper with parallel season/show pack queries."""

import re

from kanso.modules import domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase


class Sources(TorrentScraperBase):
    provider_id = 'piratebay'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['piratebay']

    def __init__(self):
        self._BASE_URL = domains.get_domain('piratebay', self._DIRECT_URL).rstrip('/')

    @staticmethod
    def _build_queries(ctx, pack_mode=None):
        titles = ctx.get('raw_titles') or ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        primary = re.sub(r'[:/\\]+', ' ', str(titles[0])).strip()
        primary = re.sub(r'\s+', ' ', primary)
        year = str(ctx.get('year') or '').strip()
        media_type = ctx.get('media_type', 'tv')

        if media_type == 'movie':
            return [f'{primary} {year}'.strip()] if year.isdigit() else [primary]

        s = int(ctx.get('season') or 1)
        e = int(ctx.get('episode') or 1)
        if pack_mode == 'season':
            return [
                f'{primary} S{s:02d}',
                f'{primary} Season {s}',
                f'{primary} S{s:02d} Complete',
            ]
        if pack_mode == 'show':
            queries = [f'{primary} Complete', f'{primary} Complete Series']
            tot = ctx.get('total_seasons')
            if tot and str(tot).isdigit() and int(tot) >= 2:
                queries.append(f'{primary} S01-S{int(tot):02d}')
            return queries

        return [f'{primary} S{s:02d}E{e:02d}']

    def _query_one(self, q, cat='0'):
        resp = http.get(f'{self._BASE_URL}/q.php', params={'q': q, 'cat': cat}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        rows = resp.json(default=[])
        if not isinstance(rows, list):
            return []
        out = []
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
                out.append(built)
        return out

    def scrape(self, ctx, pack_mode=None):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        queries = self._build_queries(ctx, pack_mode=pack_mode)
        if not queries:
            return []

        if len(queries) == 1:
            raw = self._query_one(queries[0], cat='0')
        else:
            raw = self.run_parallel([lambda q=q: self._query_one(q, cat='0') for q in queries], max_workers=3)

        # For non-anime third-party queries, let CocoTorrentAdapter + filters perform strict title/year/pack filtering
        if not ctx.get('is_anime'):
            return self.dedupe_and_filter(raw, target_titles=[], min_score=0)
        return self.dedupe_and_filter(raw, titles)


class source(CocoTorrentAdapter):
    priority = 6
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'piratebay'
