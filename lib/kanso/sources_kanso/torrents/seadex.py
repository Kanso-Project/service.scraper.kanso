# -*- coding: utf-8 -*-
"""Standalone SeaDex (releases.moe) curated torrent scraper (AniList ID native, anime-only, pack-capable)."""

import base64
import re
from urllib.parse import quote

from kanso.modules import control, domains, http, id_bridge
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_VIDEO_FILE_RE = re.compile(r'\.(?:mkv|mp4|avi|m2ts|ts|webm|mov|wmv)$', re.IGNORECASE)
_EPISODE_TOKEN_RE = re.compile(
    r'\s*(?:\bS\d{1,2}E\d{1,4}(?:v\d)?\b|-\s?\d{1,4}(?:v\d)?(?=[\s\[(._]|$))',
    re.IGNORECASE,
)
_EXTRA_VIDEO_RE = re.compile(
    r'(?:^|[/\\_\s\-\[(])(?:ncop|nced|creditless|pv|cm|menu|trailer|teaser|preview|extras?|specials?)(?:[/\\_\s\-\]).0-9]|$)',
    re.IGNORECASE,
)
_HEX40_RE = re.compile(r'^[0-9a-fA-F]{40}$')
_B32_RE = re.compile(r'^[A-Za-z2-7]{32}$')
_TRACKERS = (
    'http://nyaa.tracker.wf:7777/announce',
    'udp://open.stat.eu:6969/announce',
    'udp://tracker.opentrackr.org:1337/announce',
    'udp://exodus.desync.com:6969/announce',
)


def normalize_info_hash(value):
    """Return lowercase 40-char hex infohash from hex or 32-char base32, else ''."""
    raw = str(value or '').strip()
    if _HEX40_RE.match(raw):
        return raw.lower()
    if _B32_RE.match(raw):
        try:
            return base64.b16encode(base64.b32decode(raw.upper())).decode('ascii').lower()
        except Exception:
            return ''
    return ''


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


def _episode_regex(ep_num):
    """Build a pure-stdlib regex matching episode number *ep_num* inside torrent filenames."""
    n = int(ep_num)
    z2 = f'{n:02d}'
    z3 = f'{n:03d}'
    nums = '|'.join(dict.fromkeys((z3, z2, str(n))))
    return re.compile(
        rf'(?:^|[\s._\-\[(])(?:e|ep|episode|s\d{{1,2}}e|-\s*)?(?:{nums})(?:v\d)?(?:[\s._\-\])]|$)',
        re.IGNORECASE,
    )


def match_episode_file_size(files, episodes):
    """Return `(episode_byte_size, main_video_count)` from a SeaDex `[(name, length), ...]` list."""
    videos = [(name, int(length or 0)) for name, length in (files or []) if _VIDEO_FILE_RE.search(name or '')]
    main_videos = [v for v in videos if not _EXTRA_VIDEO_RE.search(v[0])]
    pool = main_videos or videos
    ep_count = len(pool)
    if not pool:
        return 0, 0
    if not episodes:
        return (pool[0][1] if ep_count == 1 else 0), ep_count
    ep_set = {int(e) for e in episodes if str(e or '').isdigit()}
    if not ep_set:
        return 0, ep_count
    if ep_count == 1 and 1 in ep_set:
        return pool[0][1], 1
    patterns = [_episode_regex(ep) for ep in sorted(ep_set)]
    for name, length in pool:
        clean = re.sub(r'\[.*?\]', '', name.rsplit('/', 1)[-1])
        if any(p.search(clean) for p in patterns):
            return length, ep_count
    return 0, ep_count


class Sources(TorrentScraperBase):
    provider_id = 'seadex'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['seadex']
    _ANILIST_URL = 'https://graphql.anilist.co'
    _TRACKERS = _TRACKERS
    _EXTRA_VIDEO = _EXTRA_VIDEO_RE

    def __init__(self):
        self._BASE_URL = domains.get_domain('seadex', self._DIRECT_URL).rstrip('/')

    @classmethod
    def anilist_by_mal(cls, mal_id):
        """Return AniList ID for a MAL ID via AniList GraphQL, or None on failure."""
        if not str(mal_id or '').isdigit():
            return None
        query = 'query ($idMal: Int) { Media(idMal: $idMal, type: ANIME) { id } }'
        resp = http.post(cls._ANILIST_URL, json_data={'query': query, 'variables': {'idMal': int(mal_id)}}, timeout=10.0)
        if not resp or not resp.ok:
            return None
        data = resp.json(default={})
        media_id = ((data.get('data') or {}).get('Media') or {}).get('id')
        return int(media_id) if str(media_id or '').isdigit() else None

    @classmethod
    def _resolve_anilist_id(cls, ctx):
        for key in ('anilist_id', 'al_id'):
            val = ctx.get(key)
            if str(val or '').isdigit():
                return int(val)
        mal_id = ctx.get('mal_id')
        if not mal_id:
            resolved = id_bridge.resolve_anime_ids(
                imdb_id=ctx.get('imdb_id'),
                tvdb_id=ctx.get('tvdb_id'),
                tmdb_id=ctx.get('tmdb_id'),
            )
            if isinstance(resolved, dict):
                if str(resolved.get('anilist_id') or '').isdigit():
                    return int(resolved['anilist_id'])
                mal_id = resolved.get('mal_id')
        return cls.anilist_by_mal(mal_id)

    @classmethod
    def _video_files(cls, files):
        if isinstance(files, dict):
            files = files.get('files') or []
        return [(name, length) for name, length in (files or []) if _VIDEO_FILE_RE.search(name or '')]

    @classmethod
    def _release_name(cls, tr):
        files = tr.get('files') or []
        videos = cls._video_files(files)
        main_videos = [v for v in videos if not _EXTRA_VIDEO_RE.search(v[0])]
        first_name = main_videos[0][0] if main_videos else (videos[0][0] if videos else (files[0][0] if files else ''))
        stem = _VIDEO_FILE_RE.sub('', first_name)
        name = _EPISODE_TOKEN_RE.sub('', stem.rsplit('/', 1)[-1]).strip()
        name = re.sub(r'\s{2,}', ' ', name)
        group = tr.get('group') or ''
        if group and group.lower() not in name.lower():
            name = f'[{group}] {name}' if name else f'[{group}] SeaDex release'
        if tr.get('dual') and 'dual audio' not in name.lower():
            name += ' [Dual Audio]'
        if len(videos) > 1:
            name += ' [Batch]'
        return name or 'SeaDex release'

    @classmethod
    def has_episode(cls, torrent, episodes):
        """Return True when a video file in *torrent* matches one of the target episode numbers."""
        videos = cls._video_files(torrent)
        if not episodes:
            return True
        ep_set = {int(e) for e in episodes if str(e or '').isdigit()}
        if not ep_set:
            return True
        if len(videos) == 1 and 1 in ep_set:
            return True
        patterns = [_episode_regex(ep) for ep in sorted(ep_set)]
        for name, _ in videos:
            path = re.sub(r'\[.*?\]', '', name.rsplit('/', 1)[-1])
            if any(p.search(path) for p in patterns):
                return True
        return False

    def fetch_torrents(self, anilist_id):
        """Fetch raw SeaDex torrents for *anilist_id* ([] if none, None on request/JSON failure)."""
        resp = http.get(
            f'{self._BASE_URL}/api/collections/entries/records',
            params={'filter': f'alID={int(anilist_id)}', 'expand': 'trs'},
            timeout=15.0,
        )
        if not resp or not resp.ok:
            status = getattr(resp, 'status_code', None) if resp is not None else None
            control.log(f'SeaDex: API fetch failed for alID={anilist_id} (status={status})', level='warning')
            return None
        payload = resp.json(default=False)
        if not isinstance(payload, dict):
            control.log(f'SeaDex: API returned non-JSON payload for alID={anilist_id}', level='warning')
            return None
        items = payload.get('items') or []
        torrents = []
        for item in items:
            if not isinstance(item, dict):
                continue
            for tr in (item.get('expand') or {}).get('trs') or []:
                if not isinstance(tr, dict):
                    continue
                info_hash = normalize_info_hash(tr.get('infoHash'))
                if not info_hash:
                    continue
                files = [
                    (str(f.get('name') or ''), int(f.get('length') or 0))
                    for f in (tr.get('files') or [])
                    if isinstance(f, dict)
                ]
                torrents.append({
                    'hash': info_hash,
                    'group': str(tr.get('releaseGroup') or ''),
                    'tracker': str(tr.get('tracker') or ''),
                    'best': bool(tr.get('isBest')),
                    'dual': bool(tr.get('dualAudio')),
                    'files': files,
                })
        return torrents

    def format_torrents_for_episode(self, torrents, episodes=None, is_movie=False):
        """Filter raw SeaDex entries by episode and return normalized plugin-ready torrent dicts."""
        selected = torrents or []
        if not is_movie and episodes:
            selected = [t for t in selected if self.has_episode(t, episodes)]
        trackers = ''.join(f'&tr={quote(t, safe="")}' for t in self._TRACKERS)
        deduped = {}
        for tr in selected:
            info_hash = tr.get('hash') or normalize_info_hash(tr.get('info_hash') or tr.get('infoHash'))
            if not info_hash or info_hash in deduped:
                continue
            files = tr.get('files') or []
            byte_size = sum(int(length or 0) for _, length in files)
            name = tr.get('name') if (tr.get('name') and not files) else self._release_name(tr)
            videos = self._video_files(files)
            ep_bytes, ep_count = match_episode_file_size(files, None if is_movie else episodes)
            if ep_count <= 0:
                main_videos = [v for v in videos if not _EXTRA_VIDEO_RE.search(v[0])]
                ep_count = len(main_videos) or len(videos)
            entry = {
                'name': name,
                'magnet': f'magnet:?xt=urn:btih:{info_hash}&dn={quote(name)}{trackers}',
                'hash': info_hash,
                'size': format_size(byte_size),
                'byte_size': byte_size,
                'seeders': 0,
                'leechers': 0,
                'downloads': 0,
                'best': bool(tr.get('best')),
            }
            if ep_bytes > 0:
                entry['episode_byte_size'] = ep_bytes
            if len(videos) > 1:
                entry['package'] = True
                entry['is_pack'] = True
                if ep_count > 1:
                    entry['pack_episode_count'] = ep_count
            deduped[info_hash] = entry
        return list(deduped.values())

    def scrape(self, ctx, pack_mode=None):
        anilist_id = self._resolve_anilist_id(ctx)
        if not anilist_id:
            return []
        torrents = self.fetch_torrents(anilist_id)
        if not torrents:
            return []
        is_movie = str(ctx.get('media_type') or '').lower() == 'movie'
        episodes = set()
        if not is_movie:
            for key in ('episode', 'season_episode', 'absolute_episode'):
                val = ctx.get(key)
                if str(val or '').isdigit():
                    episodes.add(int(val))
        entries = self.format_torrents_for_episode(torrents, episodes=episodes or None, is_movie=is_movie)
        raw = []
        for entry in entries:
            built = self.build_raw_source(
                'seadex',
                entry['name'],
                entry['hash'],
                size_bytes=entry['byte_size'],
                seeders=0,
            )
            if built:
                built['best'] = entry['best']
                built['magnet'] = entry['magnet']
                if entry.get('episode_byte_size'):
                    built['episode_byte_size'] = entry['episode_byte_size']
                if entry.get('package') or entry.get('is_pack'):
                    built['package'] = True
                    built['is_pack'] = True
                if entry.get('pack_episode_count'):
                    built['pack_episode_count'] = entry['pack_episode_count']
                built.setdefault('info', [])
                if 'SEADEX' not in built['info']:
                    built['info'].append('SEADEX')
                if entry['best'] and 'BEST' not in built['info']:
                    built['info'].append('BEST')
                if pack_mode in ('season', 'show'):
                    built['true_size'] = True
                raw.append(built)
        raw.sort(key=lambda r: not r.get('best'))
        return self.dedupe_and_filter(raw, target_titles=[], min_score=0)


class source(CocoTorrentAdapter):
    priority = 1
    pack_capable = True
    hasMovies = True
    hasEpisodes = True
    anime_only = True
    scraper_cls = Sources
    provider_name = 'seadex'
