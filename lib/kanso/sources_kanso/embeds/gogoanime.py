# -*- coding: utf-8 -*-
"""Standalone GoGoAnime embed scraper (multi-server candidate list, zero-soupsieve BS4)."""

import urllib.parse

from bs4 import BeautifulSoup

from kanso.modules import domains, http, source_utils
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase


class Sources(EmbedScraperBase):
    provider_id = 'gogo'

    def scrape(self, ctx):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        episode = int(ctx.get('episode') or 1)
        base = domains.get_domain('gogo', domains.DEFAULT_DOMAINS['gogo']).rstrip('/')

        resp = http.get(f'{base}/search.html', params={'keyword': titles[0]}, timeout=8.0)
        if not resp or not resp.ok:
            return []
        soup = BeautifulSoup(resp.text, 'html.parser')
        items_ul = soup.find('ul', class_='items')
        if not items_ul:
            return []

        best_slug = None
        best_score = 0
        for li in items_ul.find_all('li'):
            p = li.find('p', class_='name')
            a = p.find('a', href=True) if p else None
            if not a:
                continue
            name = (a.get('title') or a.get_text() or '').strip()
            score = source_utils.score_title_candidate(name, titles)
            if score > best_score:
                best_score = score
                best_slug = str(a['href']).rstrip('/').split('/')[-1]
        if not best_slug or best_score < 60:
            return []

        ep_resp = http.get(f'{base}/{best_slug}-episode-{episode}', timeout=8.0)
        if not ep_resp or not ep_resp.ok:
            return []
        ep_soup = BeautifulSoup(ep_resp.text, 'html.parser')
        muti = ep_soup.find('div', class_='anime_muti_link')
        if not muti:
            return []
        out = []
        for a in muti.find_all('a', attrs={'data-video': True}):
            video_url = str(a.get('data-video') or '').strip()
            if video_url.startswith('//'):
                video_url = 'https:' + video_url
            if not video_url.startswith('http'):
                continue
            srv_name = (a.get_text(strip=True) or 'vidcdn').replace('Choose this server', '').strip() or 'vidcdn'
            if not self.server_allowed(srv_name):
                continue
            lang = 'dub' if best_slug.endswith('-dub') else 'sub'
            built = self.build_embed_source(
                provider='gogo',
                server=srv_name,
                url=video_url,
                lang=lang,
                quality='1080p',
                headers={'Referer': f'{base}/', 'User-Agent': http.DEFAULT_USER_AGENT},
                release_title=f"{titles[0]} Ep {episode} [GoGoAnime {srv_name} {lang.upper()}]",
            )
            if built:
                out.append(built)
        return out


class source(CocoEmbedAdapter):
    priority = 10
    scraper_cls = Sources
    provider_name = 'gogo'
