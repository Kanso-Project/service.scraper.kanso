# -*- coding: utf-8 -*-
"""Standalone GoGoAnime/Anitaku embed scraper (Animestream + legacy HTML, zero-soupsieve BS4)."""

import base64
import re
import urllib.parse

from bs4 import BeautifulSoup

from kanso.modules import domains, http, source_utils
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase

_IFRAME_SRC_RE = re.compile(r'<iframe[^>]+src=["\']([^"\']+)["\']', re.I)


def _decode_iframe_payload(raw_val):
    val = str(raw_val or '').strip()
    if not val:
        return ''
    if val.startswith(('http://', 'https://', '//')):
        return ('https:' + val) if val.startswith('//') else val
    candidates = [val]
    try:
        pad = '=' * (-len(val) % 4)
        decoded = base64.b64decode(val + pad).decode('utf-8', errors='replace')
        if decoded:
            candidates.insert(0, decoded)
    except Exception:
        pass
    for text in candidates:
        m = _IFRAME_SRC_RE.search(text)
        if m:
            src = m.group(1).strip()
            if src.startswith('//'):
                src = 'https:' + src
            if src.startswith(('http://', 'https://')):
                return src
        if text.startswith(('http://', 'https://')):
            return text
    return ''


def _normalize_server_name(label, url):
    low = (label or '').lower()
    host = urllib.parse.urlparse(url or '').netloc.lower()
    if any(k in host for k in ('megaplay', 'megacloud', 'megaup', 'megaf', 'rabbitstream', 'rapid-cloud')) or 'megacloud' in low or 'megaplay' in low:
        return 'megacloud'
    if 'streamwish' in low or any(k in host for k in ('streamwish', 'wishembed', 'filelions')):
        return 'streamwish'
    if 'mp4upload' in low or 'mp4upload' in host:
        return 'mp4upload'
    if 'dood' in low or 'dood' in host:
        return 'doodstream'
    if 'filemoon' in low or any(k in host for k in ('filemoon', 'kerapoxy')):
        return 'filemoon'
    if 'streamtape' in low or 'streamtape' in host:
        return 'streamtape'
    return low.replace('choose this server', '').strip() or 'vidcdn'


class Sources(EmbedScraperBase):
    provider_id = 'gogo'

    @staticmethod
    def _parse_candidates(html, base):
        soup = BeautifulSoup(html, 'html.parser')
        found = []
        for bsx in soup.find_all('div', class_='bsx'):
            a = bsx.find('a', href=True)
            if not a:
                continue
            href = str(a['href']).strip()
            slug = [p for p in urllib.parse.urlparse(href).path.split('/') if p]
            if not slug or '-episode-' in slug[-1].lower():
                continue
            name = (a.get('title') or a.get_text(strip=True) or '').strip()
            found.append((slug[-1], name, urllib.parse.urljoin(f'{base}/', href)))

        items_ul = soup.find('ul', class_='items')
        if items_ul:
            for li in items_ul.find_all('li'):
                p = li.find('p', class_='name')
                a = p.find('a', href=True) if p else None
                if not a:
                    continue
                href = str(a['href']).strip()
                slug = href.rstrip('/').split('/')[-1]
                name = (a.get('title') or a.get_text() or '').strip()
                found.append((slug, name, urllib.parse.urljoin(f'{base}/', href)))
        return found

    @staticmethod
    def _extract_servers(html):
        soup = BeautifulSoup(html, 'html.parser')
        out = []
        seen = set()

        def _add(label, url):
            url = (url or '').strip()
            if url.startswith('//'):
                url = 'https:' + url
            if not url.startswith(('http://', 'https://')) or url in seen:
                return
            seen.add(url)
            out.append((label or 'vidcdn', url))

        muti = soup.find('div', class_='anime_muti_link')
        if muti:
            for a in muti.find_all('a', attrs={'data-video': True}):
                _add(a.get_text(strip=True), a.get('data-video'))

        for sel in soup.find_all('select'):
            sel_name = str(sel.get('name') or '').lower()
            sel_cls = ' '.join(sel.get('class') or []).lower()
            if 'mirror' not in sel_name and 'mirror' not in sel_cls:
                continue
            for opt in sel.find_all('option'):
                _add(opt.get_text(strip=True), _decode_iframe_payload(opt.get('value')))

        for btn in soup.find_all('button', attrs={'data-value': True}):
            _add(btn.get('aria-label') or btn.get_text(strip=True), _decode_iframe_payload(btn.get('data-value')))

        if not out:
            for cls_name in ('player-embed', 'video-content', 'play-video'):
                box = soup.find(class_=cls_name)
                if box:
                    for iframe in box.find_all('iframe'):
                        _add('embed', iframe.get('src') or iframe.get('data-src'))
        return out

    def scrape(self, ctx):
        titles = ctx.get('titles') or ([ctx['title']] if ctx.get('title') else [])
        if not titles:
            return []
        episode = int(ctx.get('episode') or 1)
        base = domains.get_domain('gogo', domains.DEFAULT_DOMAINS['gogo']).rstrip('/')

        resp = http.get(f'{base}/', params={'s': titles[0]}, timeout=8.0)
        candidates = self._parse_candidates(resp.text, base) if (resp and resp.ok) else []
        if not candidates:
            legacy_resp = http.get(f'{base}/search.html', params={'keyword': titles[0]}, timeout=8.0)
            if legacy_resp and legacy_resp.ok:
                candidates = self._parse_candidates(legacy_resp.text, base)
        if not candidates:
            return []

        best_slug = None
        best_url = None
        best_score = 0
        for slug, name, series_url in candidates:
            score = source_utils.score_title_candidate(name, titles)
            if score > best_score:
                best_score = score
                best_slug = slug
                best_url = series_url
        if not best_slug or best_score < 60:
            return []

        ep_resp = http.get(f'{base}/{best_slug}-episode-{episode}/', timeout=8.0)
        servers = self._extract_servers(ep_resp.text) if (ep_resp and ep_resp.ok) else []
        if not servers and best_url:
            ser_resp = http.get(best_url, timeout=8.0)
            if ser_resp and ser_resp.ok:
                ser_soup = BeautifulSoup(ser_resp.text, 'html.parser')
                epl = ser_soup.find('div', class_='eplister')
                ep_re = re.compile(rf'-episode-{episode}/?$', re.I)
                for a in (epl.find_all('a', href=True) if epl else []):
                    if ep_re.search(a['href']):
                        ep_resp2 = http.get(urllib.parse.urljoin(f'{base}/', a['href']), timeout=8.0)
                        if ep_resp2 and ep_resp2.ok:
                            servers = self._extract_servers(ep_resp2.text)
                        break
        if not servers:
            return []

        out = []
        for label, video_url in servers:
            srv_name = _normalize_server_name(label, video_url)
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
