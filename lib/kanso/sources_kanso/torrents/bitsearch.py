# -*- coding: utf-8 -*-
"""Standalone Bitsearch torrent scraper (zero-soupsieve BS4)."""

from bs4 import BeautifulSoup

from kanso.modules import domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase


class Sources(TorrentScraperBase):
    provider_id = 'bitsearch'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['bitsearch']

    def __init__(self):
        self._BASE_URL = domains.get_domain('bitsearch', self._DIRECT_URL).rstrip('/')

    @classmethod
    def _parse_html(cls, html):
        if not html:
            return []
        soup = BeautifulSoup(html, 'html.parser')
        out = []
        for card in soup.find_all('li', class_='search-result'):
            h5 = card.find('h5')
            title = h5.get_text(strip=True) if h5 else ''
            magnet = ''
            for a in card.find_all('a', href=True):
                if str(a['href']).startswith('magnet:'):
                    magnet = a['href']
                    break
            stats = card.find('div', class_='stats')
            size_txt = '0'
            seeders = 0
            if stats:
                divs = [d.get_text(strip=True) for d in stats.find_all('div')]
                if len(divs) >= 2:
                    size_txt = divs[1]
                if len(divs) >= 3 and divs[2].isdigit():
                    seeders = int(divs[2])
            built = cls.build_raw_source('bitsearch', title, '', magnet=magnet, size_bytes=size_txt, seeders=seeders)
            if built:
                out.append(built)
        return out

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

        resp = http.get(f'{self._BASE_URL}/search', params={'q': q, 'sort': 'seeders'}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        return self.dedupe_and_filter(self._parse_html(resp.text), titles)


class source(CocoTorrentAdapter):
    priority = 5
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = Sources
    provider_name = 'bitsearch'
