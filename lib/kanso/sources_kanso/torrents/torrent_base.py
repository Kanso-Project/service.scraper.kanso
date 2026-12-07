# -*- coding: utf-8 -*-
"""Shared base classes for standalone Kanso torrent scrapers + CocoScrapers/Umbrella adapter."""

from concurrent.futures import ThreadPoolExecutor
import re
import threading

from kanso.modules import control, domains, filters, id_bridge, source_utils

_HASH_RE = re.compile(r'(?i)btih:([a-f0-9]{40}|[a-z2-7]{32})')
_BATCH_RE = re.compile(
    r'(?i)(?:\b(batch|complete|season\s*\d+|s\d{1,2}\s*[-–~]\s*s?\d{1,2}|01\s*[-–~]\s*\d{2,3})\b|\bs\d{1,2}(?!e\d)\b)'
)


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
    anime_only = False
    scraper_cls = None
    provider_name = ''

    def __init__(self):
        self.language = ['en']
        self.min_seeders = 0

    def _should_skip_non_anime(self, ctx):
        if not self.anime_only:
            return False
        if ctx.get('is_anime'):
            return False
        if not ctx.get('has_mappings_db'):
            return False
        return control.get_bool('filter.skip_anime_providers_for_non_anime', True)

    def _is_non_anime_coco(self, ctx):
        return (not self.anime_only) and (not ctx.get('is_anime'))

    def sources(self, data, hostDict=None):
        if not data or self.scraper_cls is None:
            return []
        ctx = id_bridge.normalize_coco_data(data)
        if self._should_skip_non_anime(ctx):
            return []

        raw_items = self.scraper_cls().scrape(ctx, pack_mode=None) or []
        out = []

        non_anime = self._is_non_anime_coco(ctx)
        strict = non_anime and control.get_bool('filter.non_anime.strict', True)
        drop_undesirables = non_anime and control.get_bool('filter.undesirables', True)
        drop_foreign = non_anime and control.get_bool('filter.foreign.single.audio', True)

        is_tv = ctx.get('media_type') == 'tv'
        title = ctx.get('title') or ''
        aliases = ctx.get('aliases') or []
        year = ctx.get('year') or ''
        airdate = ctx.get('airdate') or None
        if is_tv and ctx.get('season') is not None and ctx.get('episode') is not None:
            hdlr = f"S{int(ctx['season']):02d}E{int(ctx['episode']):02d}"
            years = None
        else:
            hdlr = year
            years = [str(int(year) - 1), str(year), str(int(year) + 1)] if year.isdigit() else None

        for item in raw_items:
            if int(item.get('seeders') or 0) < self.min_seeders:
                continue
            if non_anime:
                raw_name = item.get('release_title') or ''
                cleaned_name = filters.clean_name(raw_name)
                if strict and not filters.check_title(title, aliases, cleaned_name, hdlr, year, years=years, airdate=airdate):
                    continue
                name_info = filters.info_from_name(
                    cleaned_name, title, year, hdlr=hdlr, episode_title=ctx.get('episode_title'), airdate=airdate,
                )
                if drop_foreign and filters.remove_foreign_single_audio(
                    name_info, raw_title=raw_name, lang_flags=item.get('lang_flags', ''),
                ):
                    continue
                if drop_undesirables and filters.remove_undesirables(name_info):
                    continue
                quality, info_tags = filters.get_release_quality(name_info, item.get('magnet'))
                out.append(
                    source_utils.to_coco_torrent_item(
                        item,
                        self.provider_name,
                        name_info=name_info,
                        quality=quality,
                        info_tags=info_tags,
                    )
                )
            else:
                out.append(source_utils.to_coco_torrent_item(item, self.provider_name))
        return out

    def sources_packs(self, data, hostDict=None, search_series=False, total_seasons=None, bypass_filter=False):
        if not data or self.scraper_cls is None or not self.pack_capable:
            return []
        d = dict(data)
        if total_seasons is not None:
            d['total_seasons'] = total_seasons
        ctx = id_bridge.normalize_coco_data(d)
        if self._should_skip_non_anime(ctx):
            return []

        pack_mode = 'show' if search_series else 'season'
        raw_items = self.scraper_cls().scrape(ctx, pack_mode=pack_mode) or []
        out = []

        non_anime = self._is_non_anime_coco(ctx)
        strict = non_anime and control.get_bool('filter.non_anime.strict', True)
        drop_undesirables = non_anime and control.get_bool('filter.undesirables', True)
        drop_foreign = non_anime and control.get_bool('filter.foreign.single.audio', True)

        title = ctx.get('title') or ''
        aliases = ctx.get('aliases') or []
        year = ctx.get('year') or ''
        imdb = ctx.get('imdb_id') or ''
        season_num = ctx.get('season') or 1
        tot_seasons = int(total_seasons) if total_seasons and str(total_seasons).isdigit() else season_num

        for item in raw_items:
            if int(item.get('seeders') or 0) < self.min_seeders:
                continue
            raw_name = item.get('release_title') or ''
            cleaned_name = filters.clean_name(raw_name)
            ep_start, ep_end = 0, 0
            last_season = tot_seasons if search_series else None

            if non_anime:
                if not bypass_filter and strict:
                    if search_series:
                        valid, last_s = filters.filter_show_pack(
                            title, aliases, imdb, year, season_num, cleaned_name, tot_seasons,
                        )
                        if not valid:
                            continue
                        last_season = last_s
                    else:
                        valid, ep_start, ep_end = filters.filter_season_pack(
                            title, aliases, year, season_num, cleaned_name,
                        )
                        if not valid:
                            continue
                elif not bypass_filter:
                    if not _BATCH_RE.search(raw_name):
                        continue

                name_info = filters.info_from_name(cleaned_name, title, year, season=season_num, pack=pack_mode)
                if drop_foreign and filters.remove_foreign_single_audio(
                    name_info, raw_title=raw_name, lang_flags=item.get('lang_flags', ''),
                ):
                    continue
                if drop_undesirables and filters.remove_undesirables(name_info):
                    continue
                quality, info_tags = filters.get_release_quality(name_info, item.get('magnet'))
                out.append(
                    source_utils.to_coco_torrent_item(
                        item,
                        self.provider_name,
                        package=pack_mode,
                        episode_start=ep_start if (not search_series and ep_start) else None,
                        episode_end=ep_end if (not search_series and ep_end) else None,
                        last_season=last_season if search_series else None,
                        name_info=name_info,
                        quality=quality,
                        info_tags=info_tags,
                        true_size=bool(item.get('true_size')),
                    )
                )
            else:
                if not bypass_filter:
                    if search_series:
                        valid, last_s = filters.filter_show_pack(
                            title, aliases, imdb, year, season_num, cleaned_name, tot_seasons,
                        )
                        if valid:
                            last_season = last_s
                        elif not _BATCH_RE.search(raw_name):
                            continue
                    else:
                        valid, ep_start, ep_end = filters.filter_season_pack(
                            title, aliases, year, season_num, cleaned_name,
                        )
                        if not valid and not _BATCH_RE.search(raw_name):
                            continue
                out.append(
                    source_utils.to_coco_torrent_item(
                        item,
                        self.provider_name,
                        package=pack_mode,
                        episode_start=ep_start if (not search_series and ep_start) else None,
                        episode_end=ep_end if (not search_series and ep_end) else None,
                        last_season=last_season if search_series else None,
                        true_size=bool(item.get('true_size')),
                    )
                )
        return out
