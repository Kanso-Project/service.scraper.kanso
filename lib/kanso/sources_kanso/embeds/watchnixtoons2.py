# -*- coding: utf-8 -*-
"""Standalone WatchNixtoons2 (WCO) embed scraper (zero-soupsieve BS4)."""

import urllib.parse

from bs4 import BeautifulSoup

from kanso.modules import domains, http, source_utils
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase


class Sources(EmbedScraperBase):
    provider_id = 'watchnixtoons2'

    def scrape(self, ctx):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        episode = int(ctx.get('episode') or 1)
        base = domains.get_domain('watchnixtoons2', domains.DEFAULT_DOMAINS['watchnixtoons2']).rstrip('/')

        resp = http.post(f'{base}/search', data={'catara': titles[0], 'konuara': 'series'}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        soup = BeautifulSoup(resp.text, 'html.parser')
        best_href = None
        best_score = 0
        for a in soup.find_all('a', href=True):
            href = str(a['href'])
            if '/anime/' not in href:
                continue
            name = (a.get('title') or a.get_text() or '').strip()
            score = source_utils.score_title_candidate(name, titles)
            if score > best_score:
                best_score = score
                best_href = urllib.parse.urljoin(f'{base}/', href)
        if not best_href or best_score < 60:
            return []

        show_resp = http.get(best_href, timeout=8.0)
        if not show_resp or not show_resp.ok:
            return []
        show_soup = BeautifulSoup(show_resp.text, 'html.parser')
        out = []
        ep_token = f'episode-{episode}'
        for a in show_soup.find_all('a', href=True):
            href = str(a['href'])
            if ep_token not in href.lower():
                continue
            full_url = urllib.parse.urljoin(f'{base}/', href)
            lang = 'dub' if 'english-dubbed' in href.lower() else 'sub'
            built = self.build_embed_source(
                provider='watchnixtoons2',
                server='wco',
                url=full_url,
                lang=lang,
                quality='720p',
                headers={'Referer': f'{base}/', 'User-Agent': http.DEFAULT_USER_AGENT},
                release_title=f"{titles[0]} Ep {episode} [WatchNixtoons2 {lang.upper()}]",
            )
            if built:
                out.append(built)
            if len(out) >= 2:
                break
        return out


class source(CocoEmbedAdapter):
    priority = 11
    scraper_cls = Sources
    provider_name = 'watchnixtoons2'
