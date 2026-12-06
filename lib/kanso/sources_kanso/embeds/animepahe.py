# -*- coding: utf-8 -*-
"""Standalone AnimePahe embed scraper (zero-soupsieve BS4, alt-domain toggle aware)."""

import re

from bs4 import BeautifulSoup

from kanso.modules import domains, http, source_utils
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase


class Sources(EmbedScraperBase):
    provider_id = 'animepahe'

    def scrape(self, ctx):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        episode = int(ctx.get('episode') or 1)
        base = domains.get_domain('animepahe', domains.DEFAULT_DOMAINS['animepahe']).rstrip('/')
        headers = {'Referer': f'{base}/', 'Cookie': '__ddg1_=;__ddg2_='}

        search_resp = http.get(f'{base}/api', params={'m': 'search', 'q': titles[0]}, headers=headers, timeout=8.0)
        if not search_resp or not search_resp.ok:
            return []
        items = (search_resp.json(default={}) or {}).get('data') or []
        best = None
        best_score = 0
        for item in items:
            score = source_utils.score_title_candidate(item.get('title', ''), titles)
            if score > best_score:
                best_score = score
                best = item
        if not best or best_score < 60 or not best.get('session'):
            return []

        anime_session = best['session']
        rel_resp = http.get(
            f'{base}/api',
            params={'m': 'release', 'id': anime_session, 'sort': 'episode_asc', 'page': '1'},
            headers=headers,
            timeout=8.0,
        )
        if not rel_resp or not rel_resp.ok:
            return []
        ep_session = None
        for ep in (rel_resp.json(default={}) or {}).get('data') or []:
            if str(ep.get('episode')) == str(episode):
                ep_session = ep.get('session')
                break
        if not ep_session:
            return []

        play_resp = http.get(f'{base}/play/{anime_session}/{ep_session}', headers=headers, timeout=8.0)
        if not play_resp or not play_resp.ok:
            return []
        soup = BeautifulSoup(play_resp.text, 'html.parser')
        out = []
        for btn in soup.find_all('button', attrs={'data-src': True}):
            src_url = str(btn.get('data-src') or '').strip()
            if not src_url.startswith('http'):
                continue
            res = str(btn.get('data-resolution') or '720')
            audio = str(btn.get('data-audio') or 'jpn').lower()
            lang = 'dub' if audio in ('eng', 'en') else 'sub'
            quality = f'{res}p' if res.isdigit() else '720p'
            if not self.server_allowed('kwik'):
                continue
            built = self.build_embed_source(
                provider='animepahe',
                server='kwik',
                url=src_url,
                lang=lang,
                quality=quality,
                headers={'Referer': f'{base}/', 'User-Agent': http.DEFAULT_USER_AGENT},
                release_title=f"{titles[0]} Ep {episode} [AnimePahe {quality} {lang.upper()}]",
            )
            if built:
                out.append(built)
        return out


class source(CocoEmbedAdapter):
    priority = 9
    scraper_cls = Sources
    provider_name = 'animepahe'
