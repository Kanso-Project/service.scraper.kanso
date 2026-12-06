# -*- coding: utf-8 -*-
"""Provider registry for Kanso Scrapers (torrents + embeds)."""

import os
from . import embeds, torrents

scraper_source = os.path.dirname(__file__)
__all__ = ['torrents', 'embeds']

torrent_source = torrents.sourcePath
torrent_providers = list(torrents.__all__)

embed_source = embeds.sourcePath
embed_providers = list(embeds.__all__)

# Map module filename -> settings key suffix (gogoanime.py -> provider.gogo)
SETTING_KEY_MAP = {
    'gogoanime': 'gogo',
}

total_providers = {
    'torrents': torrent_providers,
    'embeds': embed_providers,
}

all_providers = torrent_providers + embed_providers
