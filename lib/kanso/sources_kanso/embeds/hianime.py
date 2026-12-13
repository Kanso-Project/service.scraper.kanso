# -*- coding: utf-8 -*-
"""Standalone HiAnime embed scraper (local-first search, lazy MALSync fallback, MegaCloud delegation)."""

import re
import urllib.parse

from bs4 import BeautifulSoup

from kanso.modules import domains, extractors, http, id_bridge, source_utils
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase


class Sources(EmbedScraperBase):
    provider_id = 'hianime'

    @staticmethod
    def _parse_search_results(html):
        if not html:
            return []
        soup = BeautifulSoup(html, 'html.parser')
        items = []
        for block in soup.find_all(class_='flw-item'):
            film_name = block.find(class_='film-name')
            link = (film_name.find('a') if film_name else None) or block.find('a', class_='film-poster-ahref')
            if not link:
                continue
            href = str(link.get('href') or '')
            m = re.search(r'-(\d+)(?:\?|$)', href)
            if not m:
                continue
            name = (link.get('title') or link.get_text() or '').strip()
            items.append({'id': m.group(1), 'name': name})
        return items

    def _resolve_anime_id(self, mirror, titles, mal_id=None, headers=None):
        candidates = {}
        had_response = False
        for kw in titles[:4]:
            url = f'{mirror}search?keyword={urllib.parse.quote_plus(kw)}'
            resp = http.get(url, headers=headers, timeout=8.0)
            if not resp or not resp.ok:
                break
            had_response = True
            for item in self._parse_search_results(resp.text):
                candidates.setdefault(item['id'], item['name'])
            if candidates:
                break

        if titles and not had_response:
            raise ConnectionError(f'Mirror {mirror} failed to load search page')

        zoro_fallback = None
        if not candidates and mal_id is not None:
            zoro_title = id_bridge.malsync_get_title(mal_id, site='Zoro')
            if zoro_title:
                url = f'{mirror}search?keyword={urllib.parse.quote_plus(zoro_title)}'
                resp = http.get(url, headers=headers, timeout=8.0)
                if resp and resp.ok:
                    for item in self._parse_search_results(resp.text):
                        candidates.setdefault(item['id'], item['name'])
                    if candidates:
                        zoro_fallback = zoro_title

        if not candidates:
            return None

        scoring_targets = list(titles) + ([zoro_fallback] if zoro_fallback else [])
        scored = [
            (cid, cname, source_utils.score_title_candidate(cname, scoring_targets))
            for cid, cname in candidates.items()
        ]
        scored.sort(key=lambda x: x[2], reverse=True)
        return scored[0][0] if scored and scored[0][2] >= 50 else None

    def scrape(self, ctx):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        episode = int(ctx.get('episode') or 1)
        mal_id = ctx.get('mal_id')
        mirrors = list(domains.DEFAULT_DOMAINS['hianime_mirrors'])
        out = []

        for mirror in mirrors:
            if domains.is_mirror_failed(mirror):
                continue
            headers = {'Referer': mirror, 'X-Requested-With': 'XMLHttpRequest'}
            try:
                anime_id = self._resolve_anime_id(mirror, titles, mal_id=mal_id, headers={'Referer': mirror})
            except ConnectionError:
                domains.mark_mirror_failure(mirror)
                continue
            if not anime_id:
                # Primary mirror loaded cleanly with 0 catalog matches — do not check fallback mirrors
                break

            ep_resp = http.get(f'{mirror}ajax/v2/episode/list/{anime_id}', headers=headers, timeout=8.0)
            if not ep_resp or not ep_resp.ok:
                domains.mark_mirror_failure(mirror)
                continue
            ep_html = (ep_resp.json(default={}) or {}).get('html') or ''
            soup = BeautifulSoup(ep_html, 'html.parser')
            ep_id = None
            for a in soup.find_all('a', attrs={'data-number': True, 'data-id': True}):
                if str(a.get('data-number')).strip() == str(episode):
                    ep_id = str(a.get('data-id')).strip()
                    break
            if not ep_id:
                # Mirror loaded episode list cleanly with no matching episode — stop without checking fallbacks
                break

            srv_resp = http.get(f'{mirror}ajax/v2/episode/servers?episodeId={ep_id}', headers=headers, timeout=8.0)
            if not srv_resp or not srv_resp.ok:
                domains.mark_mirror_failure(mirror)
                continue
            srv_html = (srv_resp.json(default={}) or {}).get('html') or ''
            srv_soup = BeautifulSoup(srv_html, 'html.parser')
            for srv in srv_soup.find_all('div', class_='server-item'):
                srv_id = srv.get('data-id')
                lang = str(srv.get('data-type') or 'sub').lower()
                srv_name = srv.get_text(strip=True) or 'hd-1'
                if not srv_id or not self.server_allowed(srv_name):
                    continue
                src_resp = http.get(f'{mirror}ajax/v2/episode/sources?id={srv_id}', headers=headers, timeout=8.0)
                if not src_resp or not src_resp.ok:
                    continue
                embed_link = (src_resp.json(default={}) or {}).get('link') or ''
                if not embed_link:
                    continue
                extracted = extractors.extract_megacloud_sources(embed_link, referer=mirror)
                if not extracted:
                    extracted = extractors.extract_megaplay_sources(embed_link, referer=mirror)
                stream_url = ''
                tracks = []
                skip = {}
                if isinstance(extracted, dict):
                    srcs = extracted.get('sources')
                    if isinstance(srcs, list) and srcs and isinstance(srcs[0], dict):
                        stream_url = srcs[0].get('file') or srcs[0].get('url') or ''
                    elif isinstance(extracted.get('url'), str):
                        stream_url = extracted['url']
                    tracks = extracted.get('tracks') or []
                    if extracted.get('intro'):
                        skip['intro'] = extracted['intro']
                    if extracted.get('outro'):
                        skip['outro'] = extracted['outro']
                if stream_url:
                    built = self.build_embed_source(
                        provider='hianime',
                        server=srv_name,
                        url=stream_url,
                        lang=lang,
                        quality='1080p',
                        headers={'Referer': mirror, 'User-Agent': http.DEFAULT_USER_AGENT},
                        subs=tracks,
                        skip=skip,
                        release_title=f"{titles[0]} Ep {episode} [HiAnime {srv_name} {lang.upper()}]",
                    )
                    if built:
                        out.append(built)
            # Primary/active mirror loaded servers cleanly — stop even if 0 streams extracted
            break
        return out


class source(CocoEmbedAdapter):
    priority = 8
    scraper_cls = Sources
    provider_name = 'hianime'
