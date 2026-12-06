# -*- coding: utf-8 -*-
"""Standalone AnimeTosho torrent scraper (8s timeout cap, sticky direct <-> translate.goog failover, zero-soupsieve BS4)."""

from bs4 import BeautifulSoup

from kanso.modules import control, domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase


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
            soup = BeautifulSoup(html, 'html.parser')
            content = soup.find('div', id='content')
            if not content:
                return None, f'missing_content(len={len(html)})'
            return content, 'ok'

        return self._fetch_with_sticky_fallback('AnimeTosho', _try_host)

    @classmethod
    def _parse_content(cls, content_div):
        if content_div is None:
            return []
        out = []
        for entry in content_div.find_all('div', class_='home_list_entry'):
            link_div = entry.find('div', class_='link')
            title_a = link_div.find('a') if link_div else None
            title = title_a.get_text(strip=True) if title_a else ''
            size_div = entry.find('div', class_='size')
            size_txt = size_div.get_text(strip=True) if size_div else '0'
            magnet = ''
            for a in entry.find_all('a', href=True):
                if str(a['href']).startswith('magnet:'):
                    magnet = a['href']
                    break
            seeders = 0
            stat = entry.find('span', title=True)
            if stat:
                t = str(stat.get('title') or '')
                if 'Seeder' in t:
                    digits = ''.join(ch for ch in t.split('/')[0] if ch.isdigit())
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
                div = self._fetch_search_content(params)
                items = self._parse_content(div)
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
    scraper_cls = Sources
    provider_name = 'animetosho'
