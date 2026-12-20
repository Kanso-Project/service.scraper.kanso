# -*- coding: utf-8 -*-
"""Comprehensive standalone test suite for service.scraper.kanso.

Runs in bare Python with ZERO xbmc* modules required, verifying:
  - Addon manifest, settings.xml / strings.po integrity, zero soupsieve & zero plugin.video.kanso imports
  - Exact Umbrella / CocoScrapers discovery, loading, sources(), pack_sources(), cfscrape shim
  - All 6 Torrent providers (Nyaa, AnimeTosho, nekoBT, Torrentio, Bitsearch, PirateBay)
  - All 5 Embed providers (AniKoto/MegaPlay, HiAnime, AnimePahe, GoGoAnime, WatchNixtoons2)
  - Title isolation invariant (exact >= 140, derivative <= 40) & sequel alias expansion
  - Bare-Python CLI (`python3 -m kanso`), Kodi default.py actions & opt-in HTTP JSON API
"""

import ast
import importlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(REPO_ROOT, 'lib')
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import kanso
import scraper_default as default_mod
import scraper_service as service_mod
from kanso import __main__ as cli_mod
from kanso.http_server import ScraperHTTPServer
from kanso.modules import control, domains, extractors, http, id_bridge, source_utils


class TestAddonIntegrityAndLeafIsolation(unittest.TestCase):
    def test_addon_xml_declares_xbmc_python_module_lib_for_umbrella(self):
        tree = ET.parse(os.path.join(REPO_ROOT, 'addon.xml'))
        root = tree.getroot()
        self.assertEqual(root.attrib['id'], 'service.scraper.kanso')
        self.assertEqual(root.attrib['provider-name'], 'Kanso Project')
        # Umbrella splits addonid by '.' and takes [-1] -> 'kanso'
        self.assertEqual(root.attrib['id'].split('.')[-1], 'kanso')

        exts = root.findall('extension')
        ext_points = [e.attrib.get('point') for e in exts]
        # First extension MUST NOT be xbmc.python.module or Kodi hides the add-on from repo browse UI
        self.assertEqual(ext_points[0], 'xbmc.service')
        ext_map = {e.attrib.get('point'): e.attrib.get('library') for e in exts}
        self.assertEqual(ext_map.get('xbmc.python.module'), 'lib')
        self.assertEqual(ext_map.get('xbmc.python.pluginsource'), 'scraper_default.py')
        self.assertEqual(ext_map.get('xbmc.service'), 'scraper_service.py')

    def test_settings_xml_and_strings_po_parity(self):
        settings_tree = ET.parse(os.path.join(REPO_ROOT, 'resources', 'settings.xml'))
        po_path = os.path.join(REPO_ROOT, 'resources', 'language', 'resource.language.en_gb', 'strings.po')
        with open(po_path, 'r', encoding='utf-8') as f:
            po_text = f.read()
        po_ids = set(re.findall(r'msgctxt\s+"#(\d+)"', po_text))

        settings_elems = settings_tree.findall('.//setting')
        self.assertGreaterEqual(len(settings_elems), 24)
        for el in settings_elems:
            for attr in ('label', 'help'):
                val = el.attrib.get(attr, '')
                if val.isdigit():
                    self.assertIn(val, po_ids, f'Missing string #{val} for setting {el.attrib.get("id")}')

    def test_zero_plugin_imports_and_zero_soupsieve_selectors(self):
        py_files = []
        for dirpath, _, filenames in os.walk(LIB_DIR):
            for fn in filenames:
                if fn.endswith('.py'):
                    py_files.append(os.path.join(dirpath, fn))
        self.assertGreaterEqual(len(py_files), 20)

        for path in py_files:
            with open(path, 'r', encoding='utf-8') as f:
                src = f.read()
            tree = ast.parse(src, filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name.startswith('resources.'),
                            f'Forbidden plugin import {alias.name} in {path}',
                        )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ''
                    self.assertFalse(
                        mod.startswith('resources.'),
                        f'Forbidden plugin import {mod} in {path}',
                    )
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    self.assertNotIn(
                        node.func.attr,
                        ('select', 'select_one'),
                        f'Forbidden soupsieve selector .{node.func.attr}() in {path}',
                    )


class TestUmbrellaAndCocoScrapersContract(unittest.TestCase):
    def setUp(self):
        control.set_setting_overrides({})
        kanso.clear_caches()

    def tearDown(self):
        control.set_setting_overrides({})
        kanso.clear_caches()

    def test_umbrella_dynamic_discovery_and_sources_contract(self):
        # Exact Umbrella tools.py:138 + sources.py:1893 + client.py:131 sequence:
        addon_id = 'service.scraper.kanso'
        pkg_name = addon_id.split('.')[-1]
        mod = importlib.import_module(pkg_name)
        fs_sources = getattr(mod, 'sources')
        self.assertTrue(callable(fs_sources))

        # Umbrella client.py:131 cfscrape import
        cf_mod = importlib.import_module(f'{pkg_name}.modules.cfscrape')
        self.assertTrue(callable(cf_mod.create_scraper))

        # Default sources() returns enabled torrents only (7 enabled by default; nekobt default false)
        default_provs = dict(fs_sources())
        self.assertEqual(set(default_provs.keys()), {'seadex', 'nyaa', 'animetosho', 'tsukihime', 'torrentio', 'bitsearch', 'piratebay'})
        for name, cls in default_provs.items():
            self.assertTrue(hasattr(cls, 'priority'))
            self.assertTrue(hasattr(cls, 'pack_capable'))
            self.assertTrue(hasattr(cls, 'hasMovies'))
            self.assertTrue(hasattr(cls, 'hasEpisodes'))
            inst = cls()
            self.assertTrue(callable(inst.sources))

        # ret_all=True includes nekobt too
        all_torrents = dict(fs_sources(ret_all=True))
        self.assertEqual(len(all_torrents), 8)
        self.assertIn('nekobt', all_torrents)

        # pack_sources() returns all 8 pack-capable torrent providers (including seadex, tsukihime, torrentio)
        packs = mod.pack_sources()
        self.assertEqual(set(packs), {'seadex', 'nyaa', 'animetosho', 'nekobt', 'tsukihime', 'torrentio', 'bitsearch', 'piratebay'})

        # Opt-in embed.umbrella_direct_passthrough includes enabled embeds in default sources()
        control.set_setting_overrides({'embed.umbrella_direct_passthrough': True})
        with_embeds = dict(fs_sources())
        self.assertIn('hianime', with_embeds)
        self.assertIn('anikoto', with_embeds)

        # Explicit specified_folders=['embeds'] returns default-enabled embeds (animepahe/gogo default false)
        control.set_setting_overrides({'embed.umbrella_direct_passthrough': False})
        only_embeds = dict(fs_sources(specified_folders=['embeds']))
        self.assertEqual(set(only_embeds.keys()), {'hianime', 'anikoto', 'watchnixtoons2'})
        all_embeds = dict(fs_sources(specified_folders=['embeds'], ret_all=True))
        self.assertEqual(set(all_embeds.keys()), {'hianime', 'anikoto', 'animepahe', 'gogoanime', 'watchnixtoons2'})

    def test_title_isolation_and_sequel_alias_invariants(self):
        self.assertGreaterEqual(source_utils.score_title_candidate('[SubsPlease] Monster - 01 (1080p).mkv', 'Monster'), 140)
        self.assertLessEqual(source_utils.score_title_candidate('[SubsPlease] Re:Monster - 01 (1080p).mkv', 'Monster'), 40)
        aliases = source_utils.expand_sequel_season_aliases(['Jujutsu Kaisen: Shibuya Incident'], season=2)
        self.assertIn('Jujutsu Kaisen Season 2', aliases)
        self.assertIn('Jujutsu Kaisen S02', aliases)


class TestAllProvidersAndAdapters(unittest.TestCase):
    def setUp(self):
        control.set_setting_overrides({})
        kanso.clear_caches()

    def tearDown(self):
        control.set_setting_overrides({})
        kanso.clear_caches()

    def test_nyaa_coco_and_pack_sources_with_sticky_fallback(self):
        h = 'a' * 40
        rss_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<rss xmlns:nyaa="https://nyaa.si/xmlns/nyaa"><channel>'
            '<item><title>[SubsPlease] Frieren - 01 (1080p) [Batch]</title>'
            f'<nyaa:infoHash>{h}</nyaa:infoHash><nyaa:size>1.4 GiB</nyaa:size><nyaa:seeders>85</nyaa:seeders></item>'
            '<item><title>[SubsPlease] Re:Frieren Derivative - 01 (1080p)</title>'
            f'<nyaa:infoHash>{"b"*40}</nyaa:infoHash><nyaa:size>500 MiB</nyaa:size><nyaa:seeders>99</nyaa:seeders></item>'
            '</channel></rss>'
        )
        # First call fails primary host, second succeeds on translate.goog fallback
        calls = []

        def fake_get(url, params=None, **kw):
            calls.append(url)
            if 'translate.goog' not in url:
                return None
            return http.Response(200, text=rss_xml)

        umbrella_data = {'tvshowtitle': 'Frieren', 'title': 'Ep 1', 'year': '2023', 'imdb': 'tt22248376', 'season': '1', 'episode': '1', 'aliases': []}
        with patch.object(http, 'get', side_effect=fake_get):
            from kanso.sources_kanso.torrents import nyaa
            items = nyaa.source().sources(umbrella_data, [])
            pack_items = nyaa.source().sources_packs(umbrella_data, [], search_series=False)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['provider'], 'nyaa')
        self.assertEqual(items[0]['hash'], h)
        self.assertEqual(items[0]['source'], 'torrent')
        self.assertTrue(items[0]['url'].startswith(f'magnet:?xt=urn:btih:{h}'))
        self.assertEqual(items[0]['quality'], '1080p')
        self.assertFalse(items[0]['direct'])
        self.assertTrue(items[0]['debridonly'])
        self.assertEqual(len(pack_items), 1)
        self.assertEqual(pack_items[0]['package'], 'season')

    def test_animetosho_nekobt_torrentio_bitsearch_piratebay(self):
        h1, h2, h3, h4, h5 = '1' * 40, '2' * 40, '3' * 40, '4' * 40, '5' * 40
        umbrella_data = {'tvshowtitle': 'Bleach', 'title': 'Ep 1', 'year': '2004', 'imdb': 'tt0434665', 'tvdb': '74796', 'season': '1', 'episode': '1', 'aliases': []}

        at_html = (
            f'<div id="content"><div class="home_list_entry"><div class="link"><a>[Judas] Bleach - 01 (1080p)</a></div>'
            f'<div class="size">350 MB</div><a href="magnet:?xt=urn:btih:{h1}">M</a><span title="42 Seeders / 5 Leechers">42</span></div></div>'
        )
        with patch.object(http, 'get', return_value=http.Response(200, text=at_html)) as mock_at:
            from kanso.sources_kanso.torrents import animetosho
            res_at = animetosho.source().sources(umbrella_data, [])
        self.assertEqual(len(res_at), 1)
        self.assertEqual(res_at[0]['hash'], h1)
        self.assertEqual(mock_at.call_args.kwargs.get('timeout'), 8.0)

        neko_media = http.Response(200, text=json.dumps({'data': {'results': [{'id': 'm1', 'tvdbId': 74796, 'title': 'Bleach'}]}}))
        neko_tor = http.Response(200, text=json.dumps({'data': {'results': [{'title': 'Bleach - 01 1080p', 'infohash': h2, 'filesize': 400000000, 'seeders': 12}]}}))
        with patch.object(http, 'get', side_effect=[neko_media, neko_tor]):
            from kanso.sources_kanso.torrents import nekobt
            res_nk = nekobt.source().sources(umbrella_data, [])
        self.assertEqual(len(res_nk), 1)
        self.assertEqual(res_nk[0]['hash'], h2)

        tio_json = json.dumps({'streams': [{'infoHash': h3, 'title': 'Bleach S01E01 1080p\n👤 55 💾 1.2 GB'}]})
        with patch.object(http, 'get', return_value=http.Response(200, text=tio_json)):
            from kanso.sources_kanso.torrents import torrentio
            res_tio = torrentio.source().sources(umbrella_data, [])
        self.assertEqual(len(res_tio), 1)
        self.assertEqual(res_tio[0]['hash'], h3)
        self.assertEqual(res_tio[0]['seeders'], 55)

        bs_html = f'<li class="search-result"><h5>Bleach S01E01 1080p</h5><a href="magnet:?xt=urn:btih:{h4}">M</a><div class="stats"><div>v</div><div>600 MB</div><div>20</div></div></li>'
        with patch.object(http, 'get', return_value=http.Response(200, text=bs_html)):
            from kanso.sources_kanso.torrents import bitsearch
            res_bs = bitsearch.source().sources(umbrella_data, [])
        self.assertEqual(len(res_bs), 1)
        self.assertEqual(res_bs[0]['hash'], h4)

        pb_json = json.dumps([{'name': 'Bleach S01E01 1080p', 'info_hash': h5, 'size': '700000000', 'seeders': '33'}])
        with patch.object(http, 'get', return_value=http.Response(200, text=pb_json)):
            from kanso.sources_kanso.torrents import piratebay
            res_pb = piratebay.source().sources(umbrella_data, [])
        self.assertEqual(len(res_pb), 1)
        self.assertEqual(res_pb[0]['hash'], h5)

    def test_embeds_anikoto_hianime_animepahe_gogo_wco_and_umbrella_passthrough(self):
        # 1. AniKoto + MegaPlay negative cache + Umbrella passthrough flag
        with patch.object(extractors, 'extract_megaplay_sources', return_value={
            'url': 'https://cdn.example/master.m3u8',
            'tracks': [],
            'headers': {'Referer': 'https://megaplay.buzz/'},
        }):
            control.set_setting_overrides({'embed.umbrella_direct_passthrough': True})
            from kanso.sources_kanso.embeds import anikoto
            items = anikoto.source().sources({'tvshowtitle': 'Bleach', 'episode': '1', 'season': '1', 'mal_id': 269}, [])
        self.assertGreaterEqual(len(items), 1)
        self.assertTrue(items[0]['direct'])
        self.assertTrue(items[0]['local'])

        # MegaPlay dead-series negative cache (strictly host-scoped per host:mal_id:lang)
        extractors.clear_dead_megaplay_cache()
        self.assertEqual(
            extractors._series_cache_key('https://WWW.MegaPlay.Buzz:443/stream/mal/60285/1/SUB'),
            'megaplay.buzz:60285:sub',
        )
        self.assertIsNone(extractors._series_cache_key('/stream/mal/60285/1/sub'))
        with patch.object(http, 'get', return_value=http.Response(200, text='<html>no player</html>')) as mock_mp:
            self.assertIsNone(extractors.extract_megaplay_sources('https://megaplay.buzz/stream/mal/60285/1/sub'))
            self.assertIsNone(extractors.extract_megaplay_sources('https://megaplay.buzz/stream/mal/60285/2/sub'))
            # Different host (zokoanime.video / megaplays.se) must NOT be poisoned by megaplay.buzz
            self.assertFalse(extractors.is_dead_megaplay_series('https://megaplays.se/stream/mal/60285/1/sub'))
            self.assertIsNone(extractors.extract_megaplay_sources('https://zokoanime.video/stream/mal/60285/1/sub'))
        self.assertEqual(mock_mp.call_count, 2)
        # Legacy un-scoped Window(10000) key ('60285:dub') must be ignored cleanly
        extractors.clear_dead_megaplay_cache()
        control.set_prop(extractors._DEAD_SERIES_PROP, json.dumps({'60285:dub': 9999999999.0}))
        self.assertFalse(extractors.is_dead_megaplay_series('https://megaplay.buzz/stream/mal/60285/1/dub'))
        extractors.clear_dead_megaplay_cache()

        # 2. HiAnime
        hi_search = '<div class="flw-item"><h3 class="film-name"><a class="dynamic-name" href="/bleach-806" title="Bleach">Bleach</a></h3></div>'
        hi_eps = json.dumps({'html': '<a data-number="1" data-id="ep1">1</a>'})
        hi_srvs = json.dumps({'html': '<div class="server-item" data-id="s1" data-type="sub">HD-1</div>'})
        hi_src = json.dumps({'link': 'https://megacloud.example/embed/abc'})
        with patch.object(http, 'get', side_effect=[
            http.Response(200, text=hi_search),
            http.Response(200, text=hi_eps),
            http.Response(200, text=hi_srvs),
            http.Response(200, text=hi_src),
        ]), patch.object(extractors, 'extract_megacloud_sources', return_value={'sources': [{'file': 'https://cdn.example/hi.m3u8'}]}):
            from kanso.sources_kanso.embeds import hianime
            res_hi = hianime.Sources().scrape({'title': 'Bleach', 'titles': ['Bleach'], 'episode': 1, 'mal_id': 269})
        self.assertEqual(len(res_hi), 1)
        self.assertEqual(res_hi[0]['url'], 'https://cdn.example/hi.m3u8')

        # 3. AnimePahe
        ap_s = json.dumps({'data': [{'title': 'Bleach', 'session': 'abc'}]})
        ap_r = json.dumps({'data': [{'episode': 1, 'session': 'ep1'}]})
        ap_p = '<button data-src="https://kwik.cx/e/123" data-resolution="1080" data-audio="jpn">1080</button>'
        with patch.object(http, 'get', side_effect=[http.Response(200, text=ap_s), http.Response(200, text=ap_r), http.Response(200, text=ap_p)]):
            from kanso.sources_kanso.embeds import animepahe
            res_ap = animepahe.Sources().scrape({'title': 'Bleach', 'titles': ['Bleach'], 'episode': 1})
        self.assertEqual(len(res_ap), 1)
        self.assertEqual(res_ap[0]['quality'], '1080p')

        # 4. GoGoAnime
        gg_s = '<ul class="items"><li><p class="name"><a href="/category/bleach" title="Bleach">Bleach</a></p></li></ul>'
        gg_e = '<div class="anime_muti_link"><a data-video="https://vidcdn.example/v1">vidcdn</a></div>'
        with patch.object(http, 'get', side_effect=[http.Response(200, text=gg_s), http.Response(200, text=gg_e)]):
            from kanso.sources_kanso.embeds import gogoanime
            res_gg = gogoanime.Sources().scrape({'title': 'Bleach', 'titles': ['Bleach'], 'episode': 1})
        self.assertEqual(len(res_gg), 1)
        self.assertEqual(res_gg[0]['server'], 'vidcdn')

        # 5. WatchNixtoons2
        wco_s = '<a href="/anime/bleach" title="Bleach">Bleach</a>'
        wco_e = '<a href="/bleach-episode-1-english-subbed">Ep 1</a>'
        with patch.object(http, 'post', return_value=http.Response(200, text=wco_s)), \
                patch.object(http, 'get', return_value=http.Response(200, text=wco_e)):
            from kanso.sources_kanso.embeds import watchnixtoons2
            res_wco = watchnixtoons2.Sources().scrape({'title': 'Bleach', 'titles': ['Bleach'], 'episode': 1})
        self.assertEqual(len(res_wco), 1)
        self.assertEqual(res_wco[0]['lang'], 'sub')

    def test_id_bridge_reads_mappings_db_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, 'mappings.db')
            conn = sqlite3.connect(db_path)
            conn.execute(
                'CREATE TABLE anime (mal_id INTEGER PRIMARY KEY, anilist_id INTEGER, anidb_id INTEGER, '
                'kitsu_id INTEGER, imdb_id TEXT, thetvdb_id INTEGER, themoviedb_id INTEGER)'
            )
            conn.execute('CREATE TABLE anime_aliases (mal_id INTEGER, title TEXT)')
            conn.execute("INSERT INTO anime VALUES (52991, 154587, 17617, 46474, 'tt22248376', 424536, 209867)")
            conn.execute("INSERT INTO anime VALUES (59978, 182255, 18886, 49240, 'tt22248376', 424536, 209867)")
            conn.execute("INSERT INTO anime_aliases VALUES (52991, 'Sousou no Frieren')")
            conn.commit()
            conn.close()

            id_bridge.set_mappings_db_path(db_path)
            id_bridge.clear_malsync_cache()
            try:
                ctx = id_bridge.normalize_coco_data({'tvshowtitle': 'Frieren', 'imdb': 'tt22248376', 'season': '1', 'episode': '1'})
                # Deterministic ORDER BY mal_id ASC selects primary 52991 first and hydrates IDs + aliases
                self.assertEqual(ctx['mal_id'], 52991)
                self.assertEqual(ctx['tvdb_id'], '424536')
                self.assertEqual(ctx['anilist_id'], 154587)
                self.assertEqual(ctx['anidb_id'], 17617)
                self.assertIn('Sousou no Frieren', ctx['aliases'])

                # resolve_anime_ids hits DB cleanly (zero network calls)
                res_db = id_bridge.resolve_anime_ids(imdb_id='tt22248376')
                self.assertEqual(res_db['mal_id'], 52991)
                self.assertEqual(res_db['anilist_id'], 154587)
                self.assertEqual(res_db['anidb_id'], 17617)
            finally:
                id_bridge.set_mappings_db_path(None)

        # resolve_anime_ids falls back to AniZip + AniList GraphQL when DB is absent/misses
        id_bridge.clear_malsync_cache()
        az_payload = {'mappings': {'mal_id': 58567, 'anidb_id': 18576, 'thetvdb_id': 389597}}
        al_payload = {'data': {'Media': {'id': 176496}}}
        with patch.object(id_bridge, '_find_mappings_db', return_value=None), \
             patch.object(http, 'get', return_value=http.Response(200, text=json.dumps(az_payload))) as m_get, \
             patch.object(http, 'post', return_value=http.Response(200, text=json.dumps(al_payload))) as m_post:
            res_api = id_bridge.resolve_anime_ids(imdb_id='tt21209876')
            self.assertEqual(res_api['mal_id'], 58567)
            self.assertEqual(res_api['anidb_id'], 18576)
            self.assertEqual(res_api['anilist_id'], 176496)
            self.assertEqual(m_get.call_count, 1)
            self.assertEqual(m_post.call_count, 1)
            # Second call is served from 24h cache (no extra HTTP)
            res_cached = id_bridge.resolve_anime_ids(imdb_id='tt21209876')
            self.assertEqual(res_cached['anilist_id'], 176496)
            self.assertEqual(m_get.call_count, 1)
        id_bridge.clear_malsync_cache()


class TestCLIHttpServerAndKodiEntrypoints(unittest.TestCase):
    def setUp(self):
        control.set_setting_overrides({})

    def tearDown(self):
        control.set_setting_overrides({})

    def test_cli_providers_and_health_json(self):
        buf = io.StringIO()
        with patch('sys.stdout', buf):
            rc = cli_mod.main(['providers'])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(len(parsed['torrents']), 8)
        self.assertEqual(len(parsed['embeds']), 5)

        buf2 = io.StringIO()
        with patch('sys.stdout', buf2):
            rc2 = cli_mod.main(['health'])
        self.assertEqual(rc2, 0)
        self.assertEqual(json.loads(buf2.getvalue())['addon_id'], 'service.scraper.kanso')

    def test_default_py_actions(self):
        self.assertEqual(default_mod.dispatch('?action=toggleAllTorrent&setting=false'), 'toggleAllTorrent')
        self.assertFalse(kanso.enabledCheck('nyaa'))
        self.assertEqual(default_mod.dispatch('?action=Defaults'), 'Defaults')
        self.assertTrue(kanso.enabledCheck('nyaa'))
        self.assertEqual(default_mod.dispatch('?action=clearCache'), 'clearCache')
        self.assertEqual(default_mod.dispatch('?action=healthCheck'), 'healthCheck')

    def test_opt_in_http_server_default_off_and_hot_toggle(self):
        ctrl = service_mod.ScraperServiceController()
        ctrl.sync_http_server()
        self.assertIsNone(ctrl._server, 'HTTP server MUST NOT start when http.enabled=false (default)')

        srv = ScraperHTTPServer(host='127.0.0.1', port=0)
        self.assertTrue(srv.start())
        try:
            port = srv.bound_port
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as r:
                health = json.loads(r.read().decode('utf-8'))
            self.assertEqual(health['status'], 'ok')
            self.assertEqual(health['addon_id'], 'service.scraper.kanso')

            with urllib.request.urlopen(f'http://127.0.0.1:{port}/providers', timeout=5) as r:
                provs = json.loads(r.read().decode('utf-8'))
            self.assertEqual(len(provs['torrents']), 8)
            self.assertEqual(len(provs['embeds']), 5)
        finally:
            srv.stop()
            self.assertFalse(srv.running)


class TestUmbrellaNonAnimeFilteringPacksAndAnimeSafety(unittest.TestCase):
    def setUp(self):
        control.set_setting_overrides({})
        id_bridge.set_mappings_db_path(None)
        kanso.clear_caches()

    def tearDown(self):
        control.set_setting_overrides({})
        id_bridge.set_mappings_db_path(None)
        kanso.clear_caches()

    def test_zero_bs4_imports_in_all_torrent_providers_and_umbrella_load(self):
        """Simulate Umbrella's runtime (bs4 absent) and assert all 6 torrent providers load & parse cleanly."""
        torrents_dir = os.path.join(LIB_DIR, 'kanso', 'sources_kanso', 'torrents')
        py_files = [fn for fn in os.listdir(torrents_dir) if fn.endswith('.py')]
        self.assertGreaterEqual(len(py_files), 7)
        for fn in py_files:
            path = os.path.join(torrents_dir, fn)
            with open(path, 'r', encoding='utf-8') as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotEqual(alias.name.split('.')[0], 'bs4', f'bs4 import forbidden in {fn}')
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotEqual(node.module.split('.')[0], 'bs4', f'bs4 import forbidden in {fn}')

        # Reload all 6 torrent modules while bs4 is actively blocked in sys.modules
        saved = {}
        for key in list(sys.modules):
            if key == 'bs4' or key.startswith('bs4.') or key.startswith('kanso.sources_kanso.torrents.'):
                saved[key] = sys.modules.pop(key)
        sys.modules['bs4'] = None
        try:
            provs = dict(kanso.sources(specified_folders=['torrents'], ret_all=True))
            self.assertEqual(set(provs.keys()), {'seadex', 'nyaa', 'animetosho', 'nekobt', 'tsukihime', 'torrentio', 'bitsearch', 'piratebay'})
            packs = kanso.pack_sources()
            self.assertEqual(set(packs), {'seadex', 'nyaa', 'animetosho', 'nekobt', 'tsukihime', 'torrentio', 'bitsearch', 'piratebay'})
        finally:
            sys.modules.pop('bs4', None)
            sys.modules.update(saved)

    def test_nyaa_pure_stdlib_html_table_parser(self):
        """Verify Nyaa HTML fallback parses table rows identically without BeautifulSoup."""
        from kanso.sources_kanso.torrents import nyaa

        h = 'e' * 40
        html_doc = (
            '<html><body><div class="table-responsive"><table><tbody>'
            '<tr><td>Anime</td>'
            '<td><a href="/view/1#comments" class="comments">3</a>'
            '<a href="/view/1" title="[SubsPlease] Frieren - 01 (1080p)">[SubsPlease] Frieren - 01 (1080p)</a></td>'
            f'<td><a href="/download/1.torrent">T</a><a href="magnet:?xt=urn:btih:{h}">M</a></td>'
            '<td>1.4 GiB</td><td>2026-01-01</td><td>120</td><td>10</td><td>500</td></tr>'
            '</tbody></table></div></body></html>'
        )
        parsed = nyaa.Sources._parse_html_or_rss(html_doc)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]['hash'], h)
        self.assertEqual(parsed[0]['seeders'], 120)
        self.assertEqual(parsed[0]['release_title'], '[SubsPlease] Frieren - 01 (1080p)')

    def test_breaking_bad_season_and_show_packs_plus_torrentio_shared_cache(self):
        """Reproduce Umbrella Breaking Bad test: single eps vs Season 1 packs vs Complete Series show packs."""
        from kanso.sources_kanso.torrents import bitsearch, piratebay, torrentio

        bb_data = {
            'tvshowtitle': 'Breaking Bad',
            'title': 'Pilot',
            'year': '2008',
            'imdb': 'tt0903747',
            'tvdb': '81189',
            'season': '1',
            'episode': '1',
            'aliases': [],
        }

        h_ep = '1' * 40
        h_s1 = '2' * 40
        h_s1_partial = '3' * 40
        h_s2 = '4' * 40
        h_show = '5' * 40
        h_show_comp = '6' * 40
        h_foreign = '7' * 40

        tio_payload = json.dumps({
            'streams': [
                {'infoHash': h_ep, 'title': 'Breaking.Bad.S01E01.Pilot.1080p.BluRay.x264-DEMAND\n👤 210 💾 2.4 GB'},
                {'infoHash': h_s1, 'title': 'Breaking.Bad.S01.1080p.BluRay.x264-DEMAND\nBreaking.Bad.S01E01.mkv\n👤 140 💾 22.5 GB'},
                {'infoHash': h_s1_partial, 'title': 'Breaking.Bad.S01E01-E07.1080p.WEB-DL.x265\n👤 35 💾 9.1 GB'},
                {'infoHash': h_s2, 'title': 'Breaking.Bad.S02.1080p.BluRay.x264-DEMAND\n👤 90 💾 38.0 GB'},
                {'infoHash': h_show, 'title': 'Breaking.Bad.S01-S05.Complete.1080p.BluRay.x265-ION10\n👤 320 💾 85.4 GB'},
                {'infoHash': h_show_comp, 'title': 'Breaking.Bad.2008-2013.The.Complete.Series.1080p.BluRay\n👤 88 💾 95.0 GB'},
                {'infoHash': h_foreign, 'title': 'Breaking.Bad.S01.1080p.BluRay.RUS.x264\n👤 60 💾 21.0 GB'},
            ]
        })

        with patch.object(http, 'get', return_value=http.Response(200, text=tio_payload)) as mock_get:
            src = torrentio.source()
            single_eps = src.sources(bb_data, [])
            season_packs = src.sources_packs(bb_data, [], search_series=False, total_seasons=5)
            show_packs = src.sources_packs(bb_data, [], search_series=True, total_seasons=5)

        # Shared cache MUST deduplicate HTTP fetch across sources() + both sources_packs() calls
        self.assertEqual(mock_get.call_count, 1)

        # Single episodes: ONLY S01E01 (no season packs, no show packs, no partial range, no RUS)
        self.assertEqual([x['hash'] for x in single_eps], [h_ep])
        self.assertEqual(single_eps[0]['quality'], '1080p')

        # Season packs: S01 full + S01E01-E07 partial (no S01E01, no S02, no S01-S05, no RUS)
        sp_by_hash = {x['hash']: x for x in season_packs}
        self.assertEqual(set(sp_by_hash.keys()), {h_s1, h_s1_partial})
        self.assertEqual(sp_by_hash[h_s1]['package'], 'season')
        self.assertTrue(sp_by_hash[h_s1].get('true_size'))
        self.assertEqual(sp_by_hash[h_s1_partial]['episode_start'], 1)
        self.assertEqual(sp_by_hash[h_s1_partial]['episode_end'], 7)

        # Show packs: S01-S05 + Complete Series (both last_season=5)
        sh_by_hash = {x['hash']: x for x in show_packs}
        self.assertEqual(set(sh_by_hash.keys()), {h_show, h_show_comp})
        self.assertEqual(sh_by_hash[h_show]['package'], 'show')
        self.assertEqual(sh_by_hash[h_show]['last_season'], 5)
        self.assertEqual(sh_by_hash[h_show_comp]['last_season'], 5)

        # PirateBay parallel season pack query finds S01 without requiring 'complete' keyword
        pb_queries = []

        def fake_pb(url, params=None, **kw):
            pb_queries.append((params or {}).get('q', ''))
            rows = [
                {'name': 'Breaking.Bad.S01.1080p.BluRay.x264', 'info_hash': h_s1, 'size': '20000000000', 'seeders': '95'},
                {'name': 'Breaking.Bad.S01E01.1080p.BluRay', 'info_hash': h_ep, 'size': '2000000000', 'seeders': '40'},
            ]
            return http.Response(200, text=json.dumps(rows))

        with patch.object(http, 'get', side_effect=fake_pb):
            pb_packs = piratebay.source().sources_packs(bb_data, [], search_series=False, total_seasons=5)
        self.assertTrue(any('S01' in q for q in pb_queries))
        self.assertTrue(any('Season 1' in q for q in pb_queries))
        self.assertEqual([x['hash'] for x in pb_packs], [h_s1])
        self.assertEqual(pb_packs[0]['package'], 'season')

        # Bitsearch pure-stdlib season pack query
        bs_html = (
            f'<li class="search-result"><h5>Breaking Bad Season 1 1080p BluRay</h5>'
            f'<a href="magnet:?xt=urn:btih:{h_s1}">M</a>'
            f'<div class="stats"><div>v</div><div>21.5 GB</div><div>75</div></div></li>'
        )
        with patch.object(http, 'get', return_value=http.Response(200, text=bs_html)):
            bs_packs = bitsearch.source().sources_packs(bb_data, [], search_series=False, total_seasons=5)
        self.assertEqual([x['hash'] for x in bs_packs], [h_s1])
        self.assertEqual(bs_packs[0]['package'], 'season')

    def test_spiderman_brand_new_day_non_anime_strict_filtering(self):
        """Reproduce Spider-Man: Brand New Day (2026) Umbrella test: reject 145-source noise, keep clean matches."""
        from kanso.sources_kanso.torrents import piratebay, torrentio

        spidey_data = {
            'title': 'Spider-Man: Brand New Day',
            'year': '2026',
            'imdb': 'tt22084616',
            'aliases': [
                {'title': 'Spider-Man 4', 'country': 'US'},
                {'title': "Marvel Studios' Spider-Man: Brand New Day", 'country': 'US'},
            ],
        }

        # Verify id_bridge does NOT strip colon prefix into bare "Spider-Man" for non-anime movies!
        ctx = id_bridge.normalize_coco_data(spidey_data)
        self.assertFalse(ctx['is_anime'])
        self.assertNotIn('Spider-Man', ctx['titles'])
        self.assertIn('Spider-Man: Brand New Day', ctx['titles'])
        self.assertIn('Spider-Man 4', ctx['titles'])

        h_good1 = 'a' * 40
        h_good_alias = 'b' * 40
        h_good_multi = 'c' * 40
        h_old_2002 = 'd' * 40
        h_old_nwh = 'e' * 40
        h_cam = 'f' * 40
        h_ts = '1' * 40
        h_hindi = '2' * 40
        h_rus = '3' * 40
        h_sample = '4' * 40
        h_tv = '5' * 40

        tio_payload = json.dumps({
            'streams': [
                {'infoHash': h_good1, 'title': 'Spider-Man.Brand.New.Day.2026.2160p.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX\n👤 400 💾 18.2 GB'},
                {'infoHash': h_good_alias, 'title': 'Spider-Man.4.2026.1080p.BluRay.x264-SPARKS\n👤 250 💾 11.4 GB'},
                {'infoHash': h_good_multi, 'title': 'Spider-Man.Brand.New.Day.2026.1080p.WEB-DL.MULTI.HINDI.ENG.x265\n👤 110 💾 6.2 GB'},
                {'infoHash': h_old_2002, 'title': 'Spider-Man.2002.1080p.BluRay.x264\n👤 900 💾 10.0 GB'},
                {'infoHash': h_old_nwh, 'title': 'Spider-Man.No.Way.Home.2021.2160p.BluRay.REMUX\n👤 800 💾 62.0 GB'},
                {'infoHash': h_cam, 'title': 'Spider-Man.Brand.New.Day.2026.1080p.HDCAM.x264-C1NEM4\n👤 500 💾 2.1 GB'},
                {'infoHash': h_ts, 'title': 'Spider-Man.Brand.New.Day.2026.720p.HDTS.TELESYNC.x264\n👤 300 💾 1.8 GB'},
                {'infoHash': h_hindi, 'title': 'Spider-Man.Brand.New.Day.2026.1080p.WEB-DL.Hindi.x264\n👤 220 💾 3.5 GB'},
                {'infoHash': h_rus, 'title': 'Spider-Man.Brand.New.Day.2026.1080p.WEB-DL.RUS.Dub\n👤 180 💾 4.0 GB'},
                {'infoHash': h_sample, 'title': 'Spider-Man.Brand.New.Day.2026.1080p.WEB-DL.SAMPLE.mkv\n👤 10 💾 50 MB'},
                {'infoHash': h_tv, 'title': 'Spider-Man.Brand.New.Day.2026.S01E01.1080p.WEB-DL\n👤 15 💾 1.2 GB'},
            ]
        })

        with patch.object(http, 'get', return_value=http.Response(200, text=tio_payload)):
            results = torrentio.source().sources(spidey_data, [])

        kept_hashes = {x['hash'] for x in results}
        self.assertEqual(kept_hashes, {h_good1, h_good_alias, h_good_multi})
        by_h = {x['hash']: x for x in results}
        self.assertEqual(by_h[h_good1]['quality'], '4K')
        self.assertIn('DV', by_h[h_good1]['info'])
        self.assertIn('ATMOS', by_h[h_good1]['info'])

        # When undesirables filter is toggled OFF, CAM/TS are accurately tagged as quality='CAM' (never '720p')
        kanso.clear_caches()
        control.set_setting_overrides({'filter.undesirables': False})
        with patch.object(http, 'get', return_value=http.Response(200, text=tio_payload)):
            with_cams = {x['hash']: x for x in torrentio.source().sources(spidey_data, [])}
        self.assertIn(h_cam, with_cams)
        self.assertEqual(with_cams[h_cam]['quality'], 'CAM')
        self.assertEqual(with_cams[h_ts]['quality'], 'CAM')
        self.assertNotIn(h_old_2002, with_cams)

        # PirateBay movie query includes the year ('2026')
        pb_qs = []
        with patch.object(http, 'get', side_effect=lambda url, params=None, **kw: (pb_qs.append((params or {}).get('q', '')), http.Response(200, text='[]'))[1]):
            piratebay.source().sources(spidey_data, [])
        self.assertTrue(pb_qs and '2026' in pb_qs[0])

    def test_anime_results_zero_regression_native_and_umbrella_mappings_db(self):
        """Verify anime in both native Kanso AND Umbrella (via mappings.db) keeps fansubs, Japanese audio & sequel aliases."""
        from kanso.sources_kanso.torrents import nyaa, torrentio

        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, 'mappings.db')
            conn = sqlite3.connect(db_path)
            conn.execute('CREATE TABLE mappings (mal_id INTEGER, imdb_id TEXT, thetvdb_id INTEGER)')
            conn.execute("INSERT INTO mappings VALUES (52991, 'tt22248376', 424536)")
            conn.commit()
            conn.close()
            id_bridge.set_mappings_db_path(db_path)

            # 1. Non-anime Breaking Bad auto-skips anime-only Nyaa when mappings.db is present (0 HTTP calls)
            bb_data = {'tvshowtitle': 'Breaking Bad', 'title': 'Pilot', 'year': '2008', 'imdb': 'tt0903747', 'season': '1', 'episode': '1', 'aliases': []}
            with patch.object(http, 'get') as mock_nyaa_skip:
                res_skip = nyaa.source().sources(bb_data, [])
            self.assertEqual(res_skip, [])
            self.assertEqual(mock_nyaa_skip.call_count, 0)

            # 2. Anime Frieren (hits mappings.db -> mal_id=52991 -> is_anime=True) DOES run Nyaa & Torrentio with zero Japanese/fansub drops!
            frieren_data = {'tvshowtitle': 'Frieren: Beyond Journeys End', 'title': 'Ep 1', 'year': '2023', 'imdb': 'tt22248376', 'season': '1', 'episode': '1', 'aliases': [{'title': 'Sousou no Frieren'}]}
            ctx_anime = id_bridge.normalize_coco_data(frieren_data)
            self.assertTrue(ctx_anime['is_anime'])
            self.assertIn('Frieren', ctx_anime['titles'])  # Anime TV sequel colon-prefix expansion preserved!

            h_jpn = '9' * 40
            h_batch = '8' * 40
            tio_anime = json.dumps({
                'streams': [
                    {'infoHash': h_jpn, 'title': '[SubsPlease] Sousou no Frieren - 01 (1080p) [JPN] [Multi-Sub]\n👤 300 💾 1.4 GB'},
                    {'infoHash': h_batch, 'title': '[EMBER] Frieren S01 01-28 (1080p) [Batch] [Dual-Audio]\n👤 180 💾 16.0 GB'},
                ]
            })
            with patch.object(http, 'get', return_value=http.Response(200, text=tio_anime)):
                res_anime = torrentio.source().sources(frieren_data, [])
                packs_anime = torrentio.source().sources_packs(frieren_data, [], search_series=False)
            self.assertEqual({x['hash'] for x in res_anime}, {h_jpn, h_batch})
            self.assertEqual([x['hash'] for x in packs_anime], [h_batch])

            # 3. Native Kanso scrape_torrents() always stays in anime mode even without mappings.db match
            kanso.clear_caches()
            with patch.object(http, 'get', return_value=http.Response(200, text=tio_anime)):
                native = kanso.scrape_torrents(
                    title='Demon Slayer: Entertainment District Arc',
                    episode=1,
                    season=2,
                    imdb='tt99999999',
                    providers=['torrentio'],
                )
            self.assertEqual(len(native), 2)

    def test_get_quality_recognizes_cam_scr_and_defaults_sd(self):
        self.assertEqual(source_utils.get_quality('Movie.2026.1080p.HDCAM.x264'), 'CAM')
        self.assertEqual(source_utils.get_quality('Movie.2026.720p.HDTS.TELESYNC'), 'CAM')
        self.assertEqual(source_utils.get_quality('Movie.2026.DVDSCR.x264'), 'SCR')
        self.assertEqual(source_utils.get_quality('Movie.2026.2160p.WEB-DL'), '4K')
        self.assertEqual(source_utils.get_quality('Movie.2026.1080p.BluRay'), '1080p')
        self.assertEqual(source_utils.get_quality('Movie.2026.720p.HDTV'), '720p')
        self.assertEqual(source_utils.get_quality('Movie.2026.UnknownRelease'), 'SD')

    def test_seadex_tsukihime_and_nekobt_non_digit_tvdb_guard(self):
        from kanso.sources_kanso.torrents import nekobt, seadex, tsukihime

        # 1. SeaDex parses hex + base32 hashes, skips redacted private hashes, prioritizes isBest
        h1 = 'a' * 40
        seadex_payload = json.dumps({
            'items': [{
                'expand': {
                    'trs': [
                        {'infoHash': '<redacted>', 'releaseGroup': 'Private', 'isBest': True, 'files': []},
                        {
                            'infoHash': h1,
                            'releaseGroup': 'EMBER',
                            'isBest': True,
                            'dualAudio': True,
                            'files': [
                                {'name': 'Frieren - 01 [1080p].mkv', 'length': 1_500_000_000},
                                {'name': 'Frieren - 02 [1080p].mkv', 'length': 1_500_000_000},
                            ],
                        },
                    ]
                }
            }]
        })
        with patch.object(http, 'get', return_value=http.Response(200, text=seadex_payload)):
            sd_res = seadex.Sources().scrape({'anilist_id': 154587, 'episode': 1, 'media_type': 'tv'})
        self.assertEqual(len(sd_res), 1)
        self.assertEqual(sd_res[0]['hash'], h1)
        self.assertIn('SEADEX', sd_res[0]['info'])
        self.assertIn('BEST', sd_res[0]['info'])
        self.assertIn('[Dual Audio]', sd_res[0]['release_title'])
        self.assertIn('[Batch]', sd_res[0]['release_title'])

        # 2. TsukiHime looks up anime by MAL ID and merges episode + batch torrents
        h2 = 'b' * 40
        h3 = 'c' * 40
        def fake_th_get(url, params=None, timeout=12.0):
            if '/v1/animes/mal/52991' in url:
                return http.Response(200, text=json.dumps({'id': 77, 'is_movie': 0}))
            if '/episodes/1' in url:
                return http.Response(200, text=json.dumps({'total': 1, 'results': [
                    {'btih': h2, 'name': '[SubsPlease] Frieren - 01 (1080p)', 'totalsize': 1_400_000_000, 'source_date': 1700000000}
                ]}))
            return http.Response(200, text=json.dumps({'results': [
                {'btih': h3, 'name': '[Judas] Frieren S01 Batch (1080p)', 'totalsize': 14_000_000_000, 'episode_no': None, 'filecount': 28, 'source_date': 1700000100}
            ]}))

        with patch.object(http, 'get', side_effect=fake_th_get):
            th_res = tsukihime.Sources().scrape({'mal_id': 52991, 'episode': 1, 'media_type': 'tv'})
        self.assertEqual({x['hash'] for x in th_res}, {h2, h3})

        # 3. nekoBT handles non-digit tvdb_id ('movie'/'OVA') without ValueError
        nb_payload = json.dumps({'data': {'results': [{'id': 99, 'title': 'Frieren', 'tvdbId': 424536, 'synonyms': []}]}})
        with patch.object(http, 'get', return_value=http.Response(200, text=nb_payload)):
            mid = nekobt.Sources()._resolve_media_id(['Frieren'], cache_key='t_non_digit', tvdb_id='movie')
        self.assertEqual(mid, 99)

    def test_scraper_default_program_menu_ends_directory_cleanly(self):
        import types
        import scraper_default

        added = []
        ended = []

        class _FakeListItem:
            def __init__(self, label=''):
                self.label = label
                self.art = {}

            def setArt(self, art):
                self.art = dict(art)

        fake_gui = types.SimpleNamespace(ListItem=_FakeListItem)
        fake_plugin = types.SimpleNamespace(
            addDirectoryItem=lambda h, url, li, isFolder=False: added.append((h, url, li.label, isFolder)),
            endOfDirectory=lambda h, succeeded=True, cacheToDisc=False: ended.append((h, succeeded, cacheToDisc)),
        )
        with patch.dict(sys.modules, {'xbmcgui': fake_gui, 'xbmcplugin': fake_plugin}):
            res = scraper_default.dispatch('', handle=42, base_url='plugin://service.scraper.kanso/')
        self.assertEqual(res, 'programMenu')
        self.assertEqual(len(added), 5)
        self.assertTrue(all(not item[3] for item in added))
        self.assertEqual(ended, [(42, True, False)])

    def test_domains_synced_defaults_and_hianime_no_fallback_on_clean_zero(self):
        self.assertEqual(domains.DEFAULT_DOMAINS['animetosho'], 'https://animetosho.net/')
        self.assertEqual(domains.DEFAULT_DOMAINS['bitsearch'], 'https://bitsearch.eu')
        self.assertEqual(domains.DEFAULT_DOMAINS['hianime'], 'https://hianime.fm/')
        self.assertEqual(domains.DEFAULT_DOMAINS['hianime_mirrors'][0], 'https://hianime.fm/')
        self.assertEqual(domains.DEFAULT_DOMAINS['animepahe'], 'https://animepahe.pw/')
        self.assertNotIn('translate.goog', domains.DEFAULT_DOMAINS['animepahe_alt'])
        self.assertEqual(domains.DEFAULT_DOMAINS['gogo'], 'https://anitaku.com.ro/')
        self.assertEqual(domains.DEFAULT_DOMAINS['anikoto'], 'https://anikoto.me/')
        self.assertEqual(domains.DEFAULT_DOMAINS['watchnixtoons2'], 'https://www.wcostream.tv/')
        self.assertFalse(control.get_bool('provider.animepahe'))
        self.assertFalse(control.get_bool('provider.gogo'))

        from kanso.sources_kanso.embeds import gogoanime as gogo_mod
        import base64
        b64_mp = base64.b64encode(b'<iframe src="https://megaplays.se/stream/mal/61967/11/sub"></iframe>').decode()
        search_html = '<div class="bsx"><a href="https://anitaku.com.ro/black-clover-season-2/" title="Black Clover Season 2">Black Clover Season 2</a></div>'
        ep_html = f'<select name="mirror"><option value="{b64_mp}">Ultra Fast Server</option></select>'

        def fake_gogo_get(url, params=None, headers=None, timeout=8.0):
            if params and 's' in params:
                return http.Response(200, text=search_html)
            if 'black-clover-season-2-episode-11' in url:
                return http.Response(200, text=ep_html)
            return http.Response(404, text='')

        with patch.object(http, 'get', side_effect=fake_gogo_get):
            gogo_res = gogo_mod.Sources().scrape({'title': 'Black Clover Season 2', 'titles': ['Black Clover Season 2'], 'episode': 11})
        self.assertEqual(len(gogo_res), 1)
        self.assertEqual(gogo_res[0]['url'], 'https://megaplays.se/stream/mal/61967/11/sub')

        from kanso.sources_kanso.embeds import hianime
        called = []

        def fake_get(url, headers=None, timeout=8.0):
            called.append(url)
            return http.Response(200, text='<html><body>No matches</body></html>')

        with patch.object(http, 'get', side_effect=fake_get), \
             patch.object(id_bridge, 'malsync_get_title', return_value=None):
            res = hianime.Sources().scrape({'title': 'Nonexistent Show', 'titles': ['Nonexistent Show'], 'episode': 1})
        self.assertEqual(res, [])
        self.assertEqual(len(called), 1)
        self.assertTrue(called[0].startswith('https://hianime.fm/'))

    def test_seadex_and_tsukihime_full_parity_features_and_edge_cases(self):
        from kanso.sources_kanso.torrents import seadex, tsukihime
        import base64

        hex_best = 'a' * 40
        b32_other = base64.b32encode(bytes.fromhex('b' * 40)).decode('ascii')

        # SeaDex: skips NCOP/NCED extras in _release_name, computes exact episode_byte_size & pack_episode_count
        sd_payload = json.dumps({
            'items': [{
                'expand': {
                    'trs': [
                        {
                            'infoHash': hex_best,
                            'releaseGroup': 'SubsPlease',
                            'isBest': True,
                            'dualAudio': True,
                            'files': [
                                {'name': 'Extras/NCOP 01.mkv', 'length': 120_000_000},
                                {'name': 'Show/Show - 01 [BD 1080p].mkv', 'length': 1_500_000_000},
                                {'name': 'Show/Show - 02 [BD 1080p].mkv', 'length': 1_650_000_000},
                            ],
                        },
                        {
                            'infoHash': b32_other,
                            'releaseGroup': 'OtherGroup',
                            'isBest': False,
                            'dualAudio': False,
                            'files': [
                                {'name': 'Show/Show - 09 [720p].mkv', 'length': 400_000_000},
                            ],
                        },
                    ],
                },
            }],
        })
        sd = seadex.Sources()
        with patch.object(http, 'get', return_value=http.Response(200, text=sd_payload)):
            raw = sd.fetch_torrents(154587)
        self.assertEqual(len(raw), 2)
        entries_ep2 = sd.format_torrents_for_episode(raw, episodes={2}, is_movie=False)
        self.assertEqual(len(entries_ep2), 1)
        self.assertEqual(entries_ep2[0]['hash'], hex_best)
        self.assertNotIn('NCOP', entries_ep2[0]['name'])
        self.assertIn('[Dual Audio]', entries_ep2[0]['name'])
        self.assertIn('[Batch]', entries_ep2[0]['name'])
        self.assertEqual(entries_ep2[0]['episode_byte_size'], 1_650_000_000)
        self.assertEqual(entries_ep2[0]['pack_episode_count'], 2)
        self.assertTrue(entries_ep2[0]['package'])

        # SeaDex negative cases: HTTP 429 and non-JSON return None (distinct from clean [])
        with patch.object(http, 'get', return_value=http.Response(429, text='Rate limited')), \
             patch.object(control, 'log') as mock_log:
            self.assertIsNone(sd.fetch_torrents(154587))
        self.assertTrue(any('status=429' in str(c.args[0]) for c in mock_log.call_args_list))
        with patch.object(http, 'get', return_value=http.Response(200, text='<html>not json</html>')):
            self.assertIsNone(sd.fetch_torrents(154587))
        with patch.object(http, 'get', return_value=http.Response(200, text='{"items":[]}')):
            self.assertEqual(sd.fetch_torrents(154587), [])
        self.assertEqual(seadex.normalize_info_hash('invalid'), '')
        self.assertEqual(seadex.format_size('bad'), '0 B')
        self.assertTrue(seadex.Sources.has_episode({'files': [('Movie.mkv', 100)]}, {1}))
        self.assertFalse(seadex.Sources.has_episode({'files': [('Movie.mkv', 100)]}, {2}))

        # TsukiHime: multi-episode hints (episode + season_episode + absolute_episode) + batch + movie
        th = tsukihime.Sources()
        ep_hash = 'c' * 40
        abs_hash = 'd' * 40
        batch_hash = 'e' * 40
        seen_urls = []

        def fake_th(url, params=None, timeout=15.0):
            seen_urls.append(url)
            if '/episodes/2' in url:
                return http.Response(200, text=json.dumps({'total': 1, 'results': [
                    {'btih': ep_hash, 'name': '[SubsPlease] Show - 02.mkv', 'totalsize': 900_000_000, 'source_date': 200},
                ]}))
            if '/episodes/14' in url:
                return http.Response(200, text=json.dumps({'total': 1, 'results': [
                    {'btih': abs_hash, 'name': '[SubsPlease] Show - 14.mkv', 'totalsize': 950_000_000, 'source_date': 210},
                ]}))
            if '/v1/torrents' in url:
                return http.Response(200, text=json.dumps({'results': [
                    {'btih': batch_hash, 'name': '[Judas] Show S01 [Batch]', 'totalsize': 8_000_000_000, 'episode_no': None, 'filecount': 12, 'source_date': 150},
                    {'btih': 'not-a-hash', 'name': 'Corrupt', 'totalsize': 10},
                ]}))
            return http.Response(404, text='')

        with patch.object(http, 'get', side_effect=fake_th):
            raw_tv = th.fetch_raw_torrents(77, episodes=[2, 14, 2], media_type='tv')
            entries_tv = th.results_to_entries(raw_tv)
            raw_mv = th.fetch_raw_torrents(77, media_type='movie')
        self.assertEqual({e['hash'] for e in entries_tv}, {ep_hash, abs_hash, batch_hash})
        batch_entry = next(e for e in entries_tv if e['hash'] == batch_hash)
        self.assertTrue(batch_entry['package'] and batch_entry['is_pack'])
        self.assertTrue(batch_entry['magnet'].startswith(f'magnet:?xt=urn:btih:{batch_hash}'))
        self.assertEqual(len(raw_mv), 2)
        self.assertEqual(tsukihime.normalize_hash('bad'), '')
        self.assertEqual(tsukihime.format_size(None), '0 B')


if __name__ == '__main__':
    unittest.main()
