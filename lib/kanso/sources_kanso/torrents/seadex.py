# -*- coding: utf-8 -*-
"""Standalone SeaDex (releases.moe) curated torrent scraper (AniList ID native, anime-only, pack-capable)."""

import base64
import re

from kanso.modules import domains, http, id_bridge
from kanso.sources_kanso.torrents.torrent_base import CocoTorrentAdapter, TorrentScraperBase

_VIDEO_FILE_RE = re.compile(r'\.(?:mkv|mp4|avi|m2ts|ts|webm|mov|wmv)$', re.IGNORECASE)
_EPISODE_TOKEN_RE = re.compile(
    r'\s*(?:\bS\d{1,2}E\d{1,4}(?:v\d)?\b|-\s?\d{1,4}(?:v\d)?(?=[\s\[(._]|$))',
    re.IGNORECASE,
)
_HEX40_RE = re.compile(r'^[0-9a-fA-F]{40}$')
_B32_RE = re.compile(r'^[A-Za-z2-7]{32}$')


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


class Sources(TorrentScraperBase):
    provider_id = 'seadex'
    _DIRECT_URL = domains.DEFAULT_DOMAINS['seadex']
    _ANILIST_URL = 'https://graphql.anilist.co'

    def __init__(self):
        self._BASE_URL = domains.get_domain('seadex', self._DIRECT_URL).rstrip('/')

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
    def _video_files(cls, files):
        return [(name, length) for name, length in files if _VIDEO_FILE_RE.search(name)]

    @classmethod
    def _release_name(cls, tr):
        files = tr.get('files') or []
        videos = cls._video_files(files)
        first_name = videos[0][0] if videos else (files[0][0] if files else '')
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

    def scrape(self, ctx, pack_mode=None):
        anilist_id = self._resolve_anilist_id(ctx)
        if not anilist_id:
            return []
        resp = http.get(
            f'{self._BASE_URL}/api/collections/entries/records',
            params={'filter': f'alID={int(anilist_id)}', 'expand': 'trs'},
            timeout=12.0,
        )
        if not resp or not resp.ok:
            return []
        payload = resp.json(default={})
        items = payload.get('items') or []
        raw = []
        for item in items:
            for tr in (item.get('expand') or {}).get('trs') or []:
                info_hash = normalize_info_hash(tr.get('infoHash'))
                if not info_hash:
                    continue
                files = [
                    (str(f.get('name') or ''), int(f.get('length') or 0))
                    for f in (tr.get('files') or [])
                    if isinstance(f, dict)
                ]
                tr_norm = {
                    'hash': info_hash,
                    'group': str(tr.get('releaseGroup') or ''),
                    'best': bool(tr.get('isBest')),
                    'dual': bool(tr.get('dualAudio')),
                    'files': files,
                }
                name = self._release_name(tr_norm)
                byte_size = sum(length for _, length in files)
                built = self.build_raw_source('seadex', name, info_hash, size_bytes=byte_size, seeders=0)
                if built:
                    built['best'] = tr_norm['best']
                    built.setdefault('info', [])
                    if 'SEADEX' not in built['info']:
                        built['info'].append('SEADEX')
                    if tr_norm['best'] and 'BEST' not in built['info']:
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
