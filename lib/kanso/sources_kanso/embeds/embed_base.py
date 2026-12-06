# -*- coding: utf-8 -*-
"""Shared base classes for standalone Kanso embed scrapers + CocoScrapers/Umbrella direct adapter."""

import re

from kanso.modules import control, id_bridge, source_utils


class EmbedScraperBase:
    """Base class for standalone anime web embed scrapers (zero plugin.video.kanso imports)."""

    provider_id = ''

    @staticmethod
    def allowed_embed_servers():
        return set(s.lower() for s in control.get_str_list('embed.config'))

    @staticmethod
    def server_allowed(server_name):
        allowed = EmbedScraperBase.allowed_embed_servers()
        if not allowed:
            return True
        return str(server_name or '').strip().lower() in allowed

    @staticmethod
    def normalize_title(text):
        return re.sub(r'\s+', ' ', re.sub(r'[^a-zA-Z0-9\s]+', ' ', str(text or ''))).strip()

    @staticmethod
    def build_embed_source(provider, server, url, lang='sub', quality='1080p', headers=None, subs=None, skip=None, release_title=''):
        if not url:
            return None
        return {
            'provider': provider,
            'server': str(server or provider),
            'url': str(url),
            'lang': str(lang or 'sub').lower(),
            'quality': str(quality or '1080p'),
            'headers': dict(headers or {}),
            'subs': list(subs or []),
            'skip': dict(skip or {}),
            'release_title': str(release_title or f'{provider} | {server} ({str(lang or "sub").upper()})'),
            'type': 'embed',
        }

    def scrape(self, ctx):
        raise NotImplementedError


class CocoEmbedAdapter:
    """CocoScrapers-compatible wrapper for Kanso embed scrapers (direct / opt-in Umbrella passthrough)."""

    priority = 8
    pack_capable = False
    hasMovies = True
    hasEpisodes = True
    scraper_cls = None
    provider_name = ''

    def __init__(self):
        self.language = ['en']

    def sources(self, data, hostDict=None):
        if not data or self.scraper_cls is None:
            return []
        ctx = id_bridge.normalize_coco_data(data)
        raw_items = self.scraper_cls().scrape(ctx) or []
        passthrough = control.get_bool('embed.umbrella_direct_passthrough', False)
        return [
            source_utils.to_coco_direct_item(item, self.provider_name, umbrella_passthrough=passthrough)
            for item in raw_items
            if item and item.get('url')
        ]

    def resolve(self, url):
        return url
