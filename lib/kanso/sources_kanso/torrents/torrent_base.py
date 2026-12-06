# -*- coding: utf-8 -*-
"""Shared base classes for standalone Kanso torrent scrapers + CocoScrapers/Umbrella adapter."""

from concurrent.futures import ThreadPoolExecutor
import re
import threading

from kanso.modules import control, domains, id_bridge, source_utils

_HASH_RE = re.compile(r'(?i)btih:([a-f0-9]{40}|[a-z2-7]{32})')
_BATCH_RE = re.compile(r'(?i)\b(batch|complete|season\s*\d+|s\d{1,2}\s*[-–]\s*s?\d{1,2}|01\s*[-–~]\s*\d{2,3})\b')


class TorrentScraperBase:
    """Zero-debrid standalone torrent scraper base with sticky alt-host failover & dedup."""

    provider_id = ''
    _DIRECT_URL = ''
    _ALT_URL = ''

    def _init_sticky_hosts(self, domain_key, direct_url, alt_url=''):
        self._BASE_URL = domains.get_domain(domain_key, direct_url) or direct_url
        self._host_lock = threading.Lock()
        self._active_base_url = self._BASE_URL
        self._fallback_base_url = direct_url if 'translate.goog' in self._BASE_URL else (alt_url or '')
        self._fallback_logged = False
        self._both_failed_logged = False

    def _fetch_with_sticky_fallback(self, provider_label, try_host_fn, url_override=None):
        with self._host_lock:
            primary_base = url_override or self._active_base_url
            fallback_base = self._fallback_base_url

        payload, primary_reason = try_host_fn(primary_base)
        if payload is not None:
            return payload

        if not url_override and fallback_base and fallback_base != primary_base:
            with self._host_lock:
                should_log = not self._fallback_logged
                if should_log:
                    self._fallback_logged = True
            if should_log:
                control.log(
                    f'{provider_label}: primary host {primary_base} failed ({primary_reason}); '
                    f'trying fallback {fallback_base}',
                    'warning',
                )
            fb_payload, fb_reason = try_host_fn(fallback_base)
            if fb_payload is not None:
                with self._host_lock:
                    if self._active_base_url == primary_base:
                        self._active_base_url = fallback_base
                        self._fallback_base_url = primary_base
                return fb_payload
            with self._host_lock:
                should_log_both = not self._both_failed_logged
                if should_log_both:
                    self._both_failed_logged = True
            if should_log_both:
                control.log(
                    f'{provider_label}: both primary ({primary_reason}) and fallback ({fb_reason}) hosts failed',
                    'warning',
                )
        return None

    @staticmethod
    def extract_hash(magnet_or_hash):
        val = str(magnet_or_hash or '').strip()
        if not val:
            return ''
        m = _HASH_RE.search(val)
        if m:
            return m.group(1).lower()
        if re.fullmatch(r'[a-fA-F0-9]{40}', val):
            return val.lower()
        return ''

    @staticmethod
    def build_raw_source(provider, release_title, info_hash, magnet='', size_bytes=0, seeders=0, pack_type=None):
        h = TorrentScraperBase.extract_hash(info_hash or magnet)
        if not h:
            return None
        title = str(release_title or '').strip()
        if not title:
            return None
        mag = str(magnet or '').strip() or source_utils.build_magnet(h, title)
        s_bytes = source_utils.parse_size_bytes(size_bytes)
        return {
            'provider': provider,
            'release_title': title,
            'hash': h,
            'magnet': mag,
            'size_bytes': s_bytes,
            'size': source_utils.format_size(s_bytes),
            'seeders': int(seeders or 0),
            'quality': source_utils.get_quality(title),
            'info': source_utils.get_info(title),
            'type': 'torrent',
            'pack_type': pack_type,
        }

    @staticmethod
    def dedupe_and_filter(items, target_titles, min_score=60):
        """Deduplicate by infohash and drop derivative/unrelated titles using Kanso title scoring."""
        seen = set()
        kept = []
        for item in items or []:
            if not item:
                continue
            h = str(item.get('hash') or '').lower()
            if not h or h in seen:
                continue
            score = source_utils.score_title_candidate(item.get('release_title', ''), target_titles) if target_titles else 140
            if score < min_score:
                continue
            seen.add(h)
            out = dict(item)
            out['title_score'] = score
            kept.append(out)
        kept.sort(key=lambda x: (x.get('title_score', 0), x.get('seeders', 0)), reverse=True)
        return kept

    @staticmethod
    def run_parallel(tasks, max_workers=4):
        if not tasks:
            return []
        results = []
        with ThreadPoolExecutor(max_workers=min(max_workers, len(tasks))) as pool:
            futs = [pool.submit(fn) for fn in tasks]
            for fut in futs:
                try:
                    res = fut.result()
                    if res:
                        results.extend(res)
                except Exception as e:
                    control.log(f'Parallel torrent task error: {e}', 'debug')
        return results

    def scrape(self, ctx, pack_mode=None):
        raise NotImplementedError


class CocoTorrentAdapter:
    """Drop-in CocoScrapers / Umbrella `source` class wrapping any TorrentScraperBase."""

    priority = 3
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    scraper_cls = None
    provider_name = ''

    def __init__(self):
        self.language = ['en']
        self.min_seeders = 0

    def sources(self, data, hostDict=None):
        if not data or self.scraper_cls is None:
            return []
        ctx = id_bridge.normalize_coco_data(data)
        raw_items = self.scraper_cls().scrape(ctx, pack_mode=None) or []
        out = []
        for item in raw_items:
            if int(item.get('seeders') or 0) < self.min_seeders:
                continue
            out.append(source_utils.to_coco_torrent_item(item, self.provider_name))
        return out

    def sources_packs(self, data, hostDict=None, search_series=False, total_seasons=None, bypass_filter=False):
        if not data or self.scraper_cls is None or not self.pack_capable:
            return []
        ctx = id_bridge.normalize_coco_data(data)
        pack_mode = 'show' if search_series else 'season'
        raw_items = self.scraper_cls().scrape(ctx, pack_mode=pack_mode) or []
        out = []
        season_num = ctx.get('season') or 1
        last_season = int(total_seasons) if total_seasons and str(total_seasons).isdigit() else season_num
        for item in raw_items:
            if not bypass_filter and not _BATCH_RE.search(item.get('release_title', '')):
                continue
            out.append(
                source_utils.to_coco_torrent_item(
                    item,
                    self.provider_name,
                    package=pack_mode,
                    last_season=last_season if pack_mode == 'show' else None,
                )
            )
        return out
