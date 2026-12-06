# -*- coding: utf-8 -*-
"""Standalone AniKoto / MegaPlay embed scraper (with 30-min dead-ID negative cache)."""

from kanso.modules import domains, extractors
from kanso.sources_kanso.embeds.embed_base import CocoEmbedAdapter, EmbedScraperBase


class Sources(EmbedScraperBase):
    provider_id = 'anikoto'

    def scrape(self, ctx):
        mal_id = ctx.get('mal_id')
        episode = ctx.get('episode') or 1
        if not mal_id:
            return []
        referer = domains.get_domain('anikoto', domains.DEFAULT_DOMAINS['anikoto'])
        out = []
        for lang in ('sub', 'dub'):
            embed_url = f'https://megaplay.buzz/stream/mal/{mal_id}/{episode}/{lang}'
            extracted = extractors.extract_megaplay_sources(embed_url, referer=referer)
            if not extracted or not extracted.get('url'):
                continue
            skip = {}
            if extracted.get('intro'):
                skip['intro'] = extracted['intro']
            if extracted.get('outro'):
                skip['outro'] = extracted['outro']
            built = self.build_embed_source(
                provider='anikoto',
                server='megaplay',
                url=extracted['url'],
                lang=lang,
                quality='1080p',
                headers=extracted.get('headers'),
                subs=extracted.get('tracks') or [],
                skip=skip,
                release_title=f"{ctx.get('title', 'Anime')} Ep {episode} [AniKoto {lang.upper()}]",
            )
            if built:
                out.append(built)
        return out


class source(CocoEmbedAdapter):
    priority = 7
    scraper_cls = Sources
    provider_name = 'anikoto'
