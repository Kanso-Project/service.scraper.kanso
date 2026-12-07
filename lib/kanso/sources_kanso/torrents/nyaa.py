# -*- coding: utf-8 -*-
"""Standalone Nyaa.si torrent scraper (100% pure-stdlib RSS + HTML parser, zero bs4, sticky failover)."""

import html as html_lib
import re
import xml.etree.ElementTree as ET

from kanso.modules import domains, http
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_NYAA_NS = {'nyaa': 'https://nyaa.si/xmlns/nyaa'}
_TBODY_RE = re.compile(r'(?is)<tbody\b[^>]*>(.*?)</tbody>')
_TR_RE = re.compile(r'(?is)<tr\b[^>]*>(.*?)</tr>')
_TD_RE = re.compile(r'(?is)<td\b[^>]*>(.*?)</td>')
_A_RE = re.compile(r'(?is)<a\b([^>]*)>(.*?)</a>')
_ATTR_RE = re.compile(r'(?is)\b([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TAG_STRIP_RE = re.compile(r'<[^>]+>')


def _parse_attrs(attr_str):
    attrs = {}
    for m in _ATTR_RE.finditer(attr_str or ''):
        attrs[m.group(1).lower()] = html_lib.unescape(m.group(2) if m.group(2) is not None else (m.group(3) or ''))
    return attrs


def _strip_tags(fragment):
    return re.sub(r'\s+', ' ', html_lib.unescape(_TAG_STRIP_RE.sub(' ', str(fragment or '')))).strip()


class Sources(TorrentScraperBase):
    provider_id = 'nyaa'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['nyaa']
    _ALT_URL = domains.DEFAULT_DOMAINS['nyaa_alt']

    def __init__(self):
        self._init_sticky_hosts('nyaa', self._DIRECT_URL, self._ALT_URL)

    def _fetch_html(self, params):
        def _try_host(base_url):
            resp = http.get(base_url, params=params, timeout=8.0)
            if not resp:
                return None, 'no_response'
            status = getattr(resp, 'status_code', 200)
            html = getattr(resp, 'text', '') or ''
            if isinstance(status, int) and status >= 400:
                return None, f'http_{status}'
            if 'table-responsive' not in html and 'No results found' not in html and '<item>' not in html and 'nyaa' not in html.lower():
                return None, f'unexpected_html(len={len(html)})'
            return html, 'ok'

        return self._fetch_with_sticky_fallback('Nyaa', _try_host)

    @classmethod
    def _parse_html_or_rss(cls, text):
        if not text:
            return []
        out = []
        stripped = text.lstrip()
        if stripped.startswith('<?xml') or '<rss' in stripped[:200]:
            try:
                root = ET.fromstring(text)
                for item in root.iter('item'):
                    title_el = item.find('title')
                    hash_el = item.find('nyaa:infoHash', _NYAA_NS)
                    size_el = item.find('nyaa:size', _NYAA_NS)
                    seed_el = item.find('nyaa:seeders', _NYAA_NS)
                    title = title_el.text.strip() if title_el is not None and title_el.text else ''
                    info_hash = hash_el.text.strip() if hash_el is not None and hash_el.text else ''
                    size_txt = size_el.text.strip() if size_el is not None and size_el.text else '0'
                    seeders = int(seed_el.text.strip()) if seed_el is not None and seed_el.text and seed_el.text.strip().isdigit() else 0
                    built = cls.build_raw_source('nyaa', title, info_hash, size_bytes=size_txt, seeders=seeders)
                    if built:
                        out.append(built)
                return out
            except Exception:
                pass

        tbody_m = _TBODY_RE.search(text)
        body_html = tbody_m.group(1) if tbody_m else text
        for row_html in _TR_RE.findall(body_html):
            tds = _TD_RE.findall(row_html)
            if len(tds) < 6:
                continue
            title = ''
            for attr_str, inner in reversed(_A_RE.findall(tds[1])):
                attrs = _parse_attrs(attr_str)
                if 'comments' not in attrs.get('class', '').split():
                    title = (attrs.get('title') or _strip_tags(inner) or '').strip()
                    break
            magnet = ''
            for attr_str, _ in _A_RE.findall(tds[2]):
                href = _parse_attrs(attr_str).get('href', '')
                if href.startswith('magnet:'):
                    magnet = href
                    break
            size_txt = _strip_tags(tds[3])
            seed_txt = _strip_tags(tds[5])
            seeders = int(seed_txt) if seed_txt.isdigit() else 0
            built = cls.build_raw_source('nyaa', title, '', magnet=magnet, size_bytes=size_txt, seeders=seeders)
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
        elif pack_mode == 'show':
            queries.append(f'{primary} Batch|Complete')
        elif pack_mode == 'season':
            queries.append(f'{primary} S{int(season):02d} Batch|Complete')
        else:
            ep_str = f'{int(episode):02d}' if episode is not None else '01'
            queries.append(f'{primary} "- {ep_str}"|"S{int(season):02d}E{ep_str}"')
            queries.append(f'{primary} Batch|Complete')

        def _run_q(q):
            params = {'f': '0', 'c': '1_2', 'q': re.sub(r'\s+', ' ', q).strip(), 's': 'seeders', 'o': 'desc'}
            html = self._fetch_html(params)
            return self._parse_html_or_rss(html)

        raw = self.run_parallel([lambda q=q: _run_q(q) for q in queries], max_workers=3)
        return self.dedupe_and_filter(raw, titles)


class source(CocoTorrentAdapter):
    priority = 2
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'nyaa'
