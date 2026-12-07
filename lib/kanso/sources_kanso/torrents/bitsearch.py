# -*- coding: utf-8 -*-
"""Standalone Bitsearch torrent scraper (100% pure-stdlib HTML parser, zero bs4, pack-capable)."""

import html as html_lib
import re
import urllib.parse

from kanso.modules import domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_CARD_RE = re.compile(r'(?is)<li\b[^>]*class="[^"]*search-result[^"]*"[^>]*>(.*?)</li>')
_H5_RE = re.compile(r'(?is)<h5\b[^>]*>(.*?)</h5>')
_MAGNET_RE = re.compile(r'(?i)href=["\'](magnet:\?[^"\']+)["\']')
_STATS_RE = re.compile(r'(?is)<div\b[^>]*class="[^"]*stats[^"]*"[^>]*>(.*?)</div>\s*(?:</div>)?')
_DIV_INNER_RE = re.compile(r'(?is)<div\b[^>]*>(.*?)</div>')
_TAG_STRIP_RE = re.compile(r'<[^>]+>')
_SIZE_INLINE_RE = re.compile(r'(?i)\b(\d+(?:[.,]\d+)?\s*(?:TB|GB|GiB|MB|MiB|KB|KiB))\b')
_SEED_INLINE_RE = re.compile(r'(?i)(?:seeders?|seeding)[^0-9]{0,12}(\d+)')


def _strip_tags(fragment):
    return re.sub(r'\s+', ' ', html_lib.unescape(_TAG_STRIP_RE.sub(' ', str(fragment or '')))).strip()


class Sources(TorrentScraperBase):
    provider_id = 'bitsearch'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['bitsearch']

    def __init__(self):
        self._BASE_URL = domains.get_domain('bitsearch', self._DIRECT_URL).rstrip('/')

    @classmethod
    def _parse_html(cls, html_text):
        if not html_text:
            return []
        out = []
        cards = _CARD_RE.findall(html_text)
        for card in cards:
            h5_m = _H5_RE.search(card)
            title = _strip_tags(h5_m.group(1)) if h5_m else ''
            mag_m = _MAGNET_RE.search(card)
            magnet = html_lib.unescape(mag_m.group(1)) if mag_m else ''
            if not title and magnet:
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(magnet).query)
                title = (qs.get('dn') or [''])[0].strip()

            size_txt = '0'
            seeders = 0
            stats_m = _STATS_RE.search(card)
            if stats_m:
                divs = [_strip_tags(d) for d in _DIV_INNER_RE.findall(stats_m.group(1))]
                if len(divs) >= 2:
                    size_txt = divs[1]
                if len(divs) >= 3:
                    digits = re.sub(r'[^0-9]', '', divs[2])
                    if digits:
                        seeders = int(digits)
            if size_txt == '0':
                sm = _SIZE_INLINE_RE.search(card)
                if sm:
                    size_txt = sm.group(1)
            if seeders == 0:
                sdm = _SEED_INLINE_RE.search(card)
                if sdm:
                    seeders = int(sdm.group(1))

            built = cls.build_raw_source('bitsearch', title, '', magnet=magnet, size_bytes=size_txt, seeders=seeders)
            if built:
                out.append(built)

        # Fallback for newer bitsearch layouts without <li class="search-result">
        if not out:
            for mag_m in _MAGNET_RE.finditer(html_text):
                magnet = html_lib.unescape(mag_m.group(1))
                qs = urllib.parse.parse_qs(urllib.parse.urlsplit(magnet).query)
                title = (qs.get('dn') or [''])[0].strip()
                if not title:
                    continue
                window = html_text[max(0, mag_m.start() - 1200):min(len(html_text), mag_m.end() + 400)]
                sm = _SIZE_INLINE_RE.search(window)
                size_txt = sm.group(1) if sm else '0'
                sdm = _SEED_INLINE_RE.search(window)
                seeders = int(sdm.group(1)) if sdm else 0
                built = cls.build_raw_source('bitsearch', title, '', magnet=magnet, size_bytes=size_txt, seeders=seeders)
                if built:
                    out.append(built)
        return out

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
            return [f'{primary} S{s:02d}', f'{primary} Season {s}']
        if pack_mode == 'show':
            queries = [f'{primary} Complete']
            tot = ctx.get('total_seasons')
            if tot and str(tot).isdigit() and int(tot) >= 2:
                queries.append(f'{primary} S01-S{int(tot):02d}')
            return queries

        return [f'{primary} S{s:02d}E{e:02d}']

    def _query_one(self, q):
        resp = http.get(f'{self._BASE_URL}/search', params={'q': q, 'sort': 'seeders'}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        return self._parse_html(resp.text)

    def scrape(self, ctx, pack_mode=None):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        queries = self._build_queries(ctx, pack_mode=pack_mode)
        if not queries:
            return []

        if len(queries) == 1:
            raw = self._query_one(queries[0])
        else:
            raw = self.run_parallel([lambda q=q: self._query_one(q) for q in queries], max_workers=3)

        if not ctx.get('is_anime'):
            return self.dedupe_and_filter(raw, target_titles=[], min_score=0)
        return self.dedupe_and_filter(raw, titles)


class source(CocoTorrentAdapter):
    priority = 5
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'bitsearch'
