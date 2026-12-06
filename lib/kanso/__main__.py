# -*- coding: utf-8 -*-
"""Bare-Python CLI entrypoint: `PYTHONPATH=lib python3 -m kanso <command>`."""

import argparse
import json
import sys

import kanso


def main(argv=None):
    parser = argparse.ArgumentParser(prog='kanso', description='Kanso Standalone Torrent & Embed Scraper CLI')
    sub = parser.add_subparsers(dest='cmd')

    sub.add_parser('providers', help='List all torrent & embed providers and their status')
    sub.add_parser('health', help='Print JSON health report')

    for name in ('torrents', 'embeds', 'all'):
        p = sub.add_parser(name, help=f'Scrape {name} sources')
        p.add_argument('--title', required=True, help='Anime/movie title')
        p.add_argument('--ep', '--episode', dest='episode', type=int, default=None, help='Episode number')
        p.add_argument('--season', type=int, default=1, help='Season number')
        p.add_argument('--imdb', default='', help='IMDb ID (e.g. tt22248376)')
        p.add_argument('--tvdb', default='', help='TVDB ID')
        p.add_argument('--mal-id', dest='mal_id', type=int, default=None, help='MyAnimeList ID')
        p.add_argument('--year', default='', help='Release year')
        p.add_argument('--movie', action='store_true', help='Treat query as a movie')
        p.add_argument('--providers', default='', help='Comma-separated provider subset')

    args = parser.parse_args(argv)
    if args.cmd == 'providers':
        print(json.dumps(kanso.list_providers(), indent=2))
        return 0
    if args.cmd == 'health':
        print(json.dumps(kanso.health_check(), indent=2))
        return 0
    if args.cmd in ('torrents', 'embeds', 'all'):
        provs = [p.strip() for p in args.providers.split(',') if p.strip()] or None
        kw = {
            'title': args.title,
            'episode': None if args.movie else (args.episode if args.episode is not None else 1),
            'season': None if args.movie else args.season,
            'year': args.year,
            'imdb': args.imdb,
            'tvdb': args.tvdb,
            'mal_id': args.mal_id,
            'media_type': 'movie' if args.movie else 'tv',
        }
        if args.cmd == 'torrents':
            res = kanso.scrape_torrents(providers=provs, **kw)
        elif args.cmd == 'embeds':
            res = kanso.scrape_embeds(providers=provs, **kw)
        else:
            res = kanso.scrape_all(**kw)
        print(json.dumps(res, indent=2))
        return 0

    parser.print_help()
    return 1


if __name__ == '__main__':
    sys.exit(main())
