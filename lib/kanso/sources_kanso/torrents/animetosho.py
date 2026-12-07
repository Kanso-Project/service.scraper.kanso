# -*- coding: utf-8 -*-
"""Standalone AnimeTosho torrent scraper (100% pure-stdlib HTML parser, zero bs4, 8s timeout, sticky failover)."""

import html as html_lib
import re

from kanso.modules import control, domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_CONTENT_ID_RE = re.compile(r'(?i)id=["\']content["\']')
_ENTRY_SPLIT_RE = re.compile(r'(?i)<div\b[^>]*class=["\'][^"\']*home_list_entry[^"\']*["\'][^>]*>')
_LINK_A_RE = re.compile(r'(?is)<div\b[^>]*class=["\'][^"\']*\blink\b[^"\']*["\'][^>]*>.*?<a\b[^>]*>(.*?)</a>')
_SIZE_DIV_RE = re.compile(r'(?is)<div\b[^>]*class=["\'][^"\']*\bsize\b[^"\']*["\'][^>]*>(.*?)</div>')
_MAGNET_RE = re.compile(r'(?i)href=["\'](magnet:\?[^"\']+)["\']')
_SEED_SPAN_RE = re.compile(r'(?i)<span\b[^>]*title=["\']([^"\']*Seeder[^"\']*)["\']')
_TAG_STRIP_RE = re.compile(r'<[^>]+>')


def _strip_tags(fragment):
    return re.sub(r'\s+', ' ', html_lib.unescape(_TAG_STRIP_RE.sub(' ', str(fragment or '')))).strip()


class Sources(TorrentScraperBase):
    provider_id = 'animetosho'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['animetosho']
    _ALT_URL = domains.DEFAULT_DOMAINS['animetosho_alt']

    def __init__(self):
        self._init_sticky_hosts('animetosho', self._DIRECT_URL, self._ALT_URL)
        self.paging = max(1, min(15, control.get_int('animetosho.paging', 1)))

    def _fetch_search_content(self, params):
        def _try_host(base_url):
            url = domains.join_url(base_url, 'search')
            resp = http.get(url, params=params, timeout=8.0)
            if not resp:
                return None, 'no_response'
            status = getattr(resp, 'status_code', 200)
            html = getattr(resp, 'text', '') or ''
            if isinstance(status, int) and status >= 400:
                return None, f'http_{status}'
            if not _CONTENT_ID_RE.search(html):
                return None, f'missing_content(len={len(html)})'
            return html, 'ok'

        return self._fetch_with_sticky_fallback('AnimeTosho', _try_host)

    @classmethod
    def _parse_content(cls, content_html):
        if not content_html:
            return []
        text = str(content_html)
        parts = _ENTRY_SPLIT_RE.split(text)
        if len(parts) <= 1:
            return []
        out = []
        for entry in parts[1:]:
            link_m = _LINK_A_RE.search(entry)
            title = _strip_tags(link_m.group(1)) if link_m else ''
            size_m = _SIZE_DIV_RE.search(entry)
            size_txt = _strip_tags(size_m.group(1)) if size_m else '0'
            mag_m = _MAGNET_RE.search(entry)
            magnet = html_lib.unescape(mag_m.group(1)) if mag_m else ''
            seeders = 0
            seed_m = _SEED_SPAN_RE.search(entry)
            if seed_m:
                raw_seed = html_lib.unescape(seed_m.group(1))
                digits = ''.join(ch for ch in raw_seed.split('/')[0] if ch.isdigit())
                if digits:
                    seeders = int(digits)
            built = cls.build_raw_source('animetosho', title, '', magnet=magnet, size_bytes=size_txt, seeders=seeders)
            if built:
                out.append(built)
        return out

    def scrape(self, ctx, pack_mode=None):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        primary = titles[0]
        media_type = ctx.get('media_type', 'tv')
        season = ctx.get('season') or 1
        episode = ctx.get('episode')

        queries = []
        if media_type == 'movie':
            queries.append(primary)
        elif pack_mode in ('season', 'show'):
            queries.append(f'{primary} batch')
        else:
            ep_str = f'{int(episode):02d}' if episode is not None else '01'
            queries.append(f'{primary} {ep_str}')
            if season and int(season) > 1:
                queries.append(f'{primary} S{int(season):02d}E{ep_str}')

        def _run_q(q):
            acc = []
            for page in range(1, self.paging + 1):
                params = {'q': q} if page == 1 else {'q': q, 'page': str(page)}
                html_doc = self._fetch_search_content(params)
                items = self._parse_content(html_doc)
                if not items:
                    break
                acc.extend(items)
            return acc

        raw = self.run_parallel([lambda q=q: _run_q(q) for q in queries], max_workers=3)
        return self.dedupe_and_filter(raw, titles)


class source(CocoTorrentAdapter):
    priority = 3
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'animetosho'
