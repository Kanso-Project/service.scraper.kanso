# -*- coding: utf-8 -*-
"""Compatibility shim for Umbrella's `import_module('<ext>.modules.cfscrape')`."""

from kanso.modules import http


class CloudflareScraper:
    """Minimal requests/cfscrape-compatible session backed by kanso.modules.http."""

    def get(self, url, **kwargs):
        return http.get(url, headers=kwargs.get('headers'), params=kwargs.get('params'), timeout=kwargs.get('timeout', 10.0))

    def post(self, url, **kwargs):
        return http.post(url, headers=kwargs.get('headers'), data=kwargs.get('data'), timeout=kwargs.get('timeout', 10.0))


def create_scraper(*_args, **_kwargs):
    return CloudflareScraper()
