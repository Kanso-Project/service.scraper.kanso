# -*- coding: utf-8 -*-
"""Standalone TsukiHime (api.tsukihime.org) ID-indexed torrent scraper (anime-only, pack-capable)."""

import base64
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from kanso.modules import control, domains, http, id_bridge
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_HASH_RE = re.compile(r'^(?:[0-9a-fA-F]{40}|[A-Za-z2-7]{32})$')
_PAGE_SIZE = 100
_TRACKERS = (
    'http://nyaa.tracker.wf:7777/announce',
    'udp://tracker.opentrackr.org:1337/announce',
    'udp://open.stealth.si:80/announce',
    'udp://exodus.desync.com:6969/announce',
)


def normalize_hash(value):
    """Return lowercase 40-char hex infohash, converting base32, or '' when invalid."""
    raw = str(value or '').strip()
    if not _HASH_RE.match(raw):
        return ''
    if len(raw) == 32:
        try:
            return base64.b32decode(raw.upper()).hex()
        except Exception:
            return ''
    return raw.lower()


def format_size(filesize_bytes):
    """Human-readable binary size string matching plugin.video.kanso formatting."""
    try:
        size = float(filesize_bytes)
    except (ValueError, TypeError):
        return '0 B'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024:
            return f'{size:.2f} {unit}'
        size /= 1024.0
    return f'{size:.2f} PB'


def build_magnet(info_hash, name):
    trackers = ''.join(f'&tr={quote(t, safe="")}' for t in _TRACKERS)
    return f'magnet:?xt=urn:btih:{info_hash}&dn={quote(name or "", safe="")}{trackers}'


class Sources(TorrentScraperBase):
    provider_id = 'tsukihime'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['tsukihime']

    def __init__(self):
        self._BASE_URL = domains.get_domain('tsukihime', self._DIRECT_URL).rstrip('/')

    def _api_get(self, path, params=None):
        resp = http.get(f'{self._BASE_URL}{path}', params=params, timeout=15.0)
        if not resp or not resp.ok:
            return None
        data = resp.json(default=False)
        return data if isinstance(data, dict) else None

    def lookup_anime(self, mal_id=None, anilist_id=None, anidb_id=None):
        """Resolve TsukiHime anime record by MAL, AniList, or AniDB ID."""
        for route, value in (('mal', mal_id), ('anilist', anilist_id), ('anidb', anidb_id)):
            if not str(value or '').isdigit():
                continue
            data = self._api_get(f'/v1/animes/{route}/{int(value)}')
            if data and data.get('id'):
                return {'id': int(data['id']), 'is_movie': int(data.get('is_movie') or 0)}
        return None

    def _lookup_anime(self, ctx):
        ids = {
            'mal': ctx.get('mal_id'),
            'anilist': ctx.get('anilist_id') or ctx.get('al_id'),
            'anidb': ctx.get('anidb_id'),
        }
        if not any(str(v or '').isdigit() for v in ids.values()):
            resolved = id_bridge.resolve_anime_ids(
                imdb_id=ctx.get('imdb_id'),
                tvdb_id=ctx.get('tvdb_id'),
                tmdb_id=ctx.get('tmdb_id'),
            )
            if isinstance(resolved, dict):
                ids['mal'] = ids['mal'] or resolved.get('mal_id')
                ids['anilist'] = ids['anilist'] or resolved.get('anilist_id')
                ids['anidb'] = ids['anidb'] or resolved.get('anidb_id')
        return self.lookup_anime(mal_id=ids['mal'], anilist_id=ids['anilist'], anidb_id=ids['anidb'])

    def _fetch_episode(self, anime_id, episode):
        results = []
        for offset in (0, _PAGE_SIZE):
            data = self._api_get(
                f'/v1/animes/{anime_id}/episodes/{int(episode)}',
                params={'limit': _PAGE_SIZE, 'offset': offset},
            )
            if not data:
                break
            results.extend(data.get('results') or [])
            if int(data.get('total') or 0) <= offset + _PAGE_SIZE:
                break
        return results

    def _fetch_batches(self, anime_id):
        data = self._api_get(
            '/v1/torrents',
            params={'anime_id': anime_id, 'limit': _PAGE_SIZE, 'sort_by': 'totalsize', 'order': 'desc'},
        )
        results = (data or {}).get('results') or []
        return [r for r in results if r.get('episode_no') is None and int(r.get('filecount') or 0) != 1]

    def fetch_raw_torrents(self, anime_id, episodes=None, media_type='tv'):
        """Fetch raw TsukiHime results for a movie or for one/more episode numbers + batches in parallel."""
        if str(media_type or '').lower() == 'movie':
            data = self._api_get('/v1/torrents', params={'anime_id': anime_id, 'limit': _PAGE_SIZE})
            return (data or {}).get('results') or []

        numbers = []
        for num in (episodes or ()):
            if str(num or '').isdigit():
                n = int(num)
                if n > 0 and n not in numbers:
                    numbers.append(n)
        tasks = [('episode', n) for n in numbers] + [('batch', None)]

        def _run(task):
            kind, number = task
            try:
                return self._fetch_batches(anime_id) if kind == 'batch' else self._fetch_episode(anime_id, number)
            except Exception as e:
                control.log(f'TsukiHime: {kind} request failed: {e}', level='warning')
                return []

        raw = []
        if len(tasks) <= 1:
            for t in tasks:
                raw.extend(_run(t))
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(tasks))) as pool:
                for chunk in pool.map(_run, tasks):
                    raw.extend(chunk)
        return raw

    @staticmethod
    def results_to_entries(results):
        """Normalize raw TsukiHime API result rows into deduplicated plugin-ready torrent entries."""
        items = []
        seen = set()
        for item in (results or []):
            if not isinstance(item, dict):
                continue
            info_hash = normalize_hash(item.get('btih'))
            if not info_hash or info_hash in seen:
                continue
            seen.add(info_hash)
            name = str(item.get('name') or '')
            size = int(item.get('totalsize') or 0)
            entry = {
                'name': name,
                'magnet': build_magnet(info_hash, name),
                'hash': info_hash,
                'size': format_size(size),
                'byte_size': size,
                'seeders': 0,
                'leechers': 0,
                'downloads': 0,
                'date': int(item.get('source_date') or 0),
            }
            if item.get('episode_no') is None and int(item.get('filecount') or 0) > 1:
                entry['package'] = True
                entry['is_pack'] = True
            items.append(entry)
        return items

    def scrape(self, ctx, pack_mode=None):
        anime = self._lookup_anime(ctx)
        if not anime:
            return []
        anime_id = anime['id']
        media_type = ctx.get('media_type', 'tv')
        ep_nums = [
            ctx.get(k)
            for k in ('episode', 'season_episode', 'absolute_episode')
            if str(ctx.get(k) or '').isdigit()
        ] or ([1] if media_type != 'movie' else [])
        raw_items = self.fetch_raw_torrents(anime_id, episodes=ep_nums, media_type=media_type)
        entries = self.results_to_entries(raw_items)

        raw = []
        for entry in entries:
            built = self.build_raw_source(
                'tsukihime',
                entry['name'],
                entry['hash'],
                size_bytes=entry['byte_size'],
                seeders=0,
            )
            if built:
                built['date'] = entry['date']
                built['magnet'] = entry['magnet']
                if entry.get('package') or entry.get('is_pack'):
                    built['package'] = True
                    built['is_pack'] = True
                if pack_mode in ('season', 'show'):
                    built['true_size'] = True
                raw.append(built)
        return self.dedupe_and_filter(raw, target_titles=[], min_score=0)


class source(CocoTorrentAdapter):
    priority = 3
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'tsukihime'
