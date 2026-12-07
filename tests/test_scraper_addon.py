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

        # Default sources() returns enabled torrents only (5 enabled by default; nekobt default false)
        default_provs = dict(fs_sources())
        self.assertEqual(set(default_provs.keys()), {'nyaa', 'animetosho', 'torrentio', 'bitsearch', 'piratebay'})
        for name, cls in default_provs.items():
            self.assertTrue(hasattr(cls, 'priority'))
            self.assertTrue(hasattr(cls, 'pack_capable'))
            self.assertTrue(hasattr(cls, 'hasMovies'))
            self.assertTrue(hasattr(cls, 'hasEpisodes'))
            inst = cls()
            self.assertTrue(callable(inst.sources))

        # ret_all=True includes nekobt too
        all_torrents = dict(fs_sources(ret_all=True))
        self.assertEqual(len(all_torrents), 6)
        self.assertIn('nekobt', all_torrents)

        # pack_sources() returns pack-capable torrent providers
        packs = mod.pack_sources()
        self.assertIn('nyaa', packs)
        self.assertIn('animetosho', packs)
        self.assertNotIn('torrentio', packs)

        # Opt-in embed.umbrella_direct_passthrough includes enabled embeds in default sources()
        control.set_setting_overrides({'embed.umbrella_direct_passthrough': True})
        with_embeds = dict(fs_sources())
        self.assertIn('hianime', with_embeds)
        self.assertIn('anikoto', with_embeds)

        # Explicit specified_folders=['embeds'] works even when passthrough is OFF
        control.set_setting_overrides({'embed.umbrella_direct_passthrough': False})
        only_embeds = dict(fs_sources(specified_folders=['embeds']))
        self.assertEqual(set(only_embeds.keys()), {'hianime', 'anikoto', 'animepahe', 'gogoanime', 'watchnixtoons2'})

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

        # MegaPlay dead-series negative cache
        extractors.clear_dead_megaplay_cache()
        with patch.object(http, 'get', return_value=http.Response(200, text='<html>no player</html>')) as mock_mp:
            self.assertIsNone(extractors.extract_megaplay_sources('https://megaplay.buzz/stream/mal/60285/1/sub'))
            self.assertIsNone(extractors.extract_megaplay_sources('https://megaplay.buzz/stream/mal/60285/2/sub'))
        self.assertEqual(mock_mp.call_count, 1)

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
            conn.execute('CREATE TABLE mappings (mal_id INTEGER, imdb_id TEXT, thetvdb_id INTEGER)')
            conn.execute("INSERT INTO mappings VALUES (52991, 'tt22248376', 424536)")
            conn.commit()
            conn.close()

            id_bridge.set_mappings_db_path(db_path)
            try:
                ctx = id_bridge.normalize_coco_data({'tvshowtitle': 'Frieren', 'imdb': 'tt22248376', 'season': '1', 'episode': '1'})
                self.assertEqual(ctx['mal_id'], 52991)
                self.assertEqual(ctx['tvdb_id'], '424536')
            finally:
                id_bridge.set_mappings_db_path(None)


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
        self.assertEqual(len(parsed['torrents']), 6)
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
            self.assertEqual(len(provs['torrents']), 6)
            self.assertEqual(len(provs['embeds']), 5)
        finally:
            srv.stop()
            self.assertFalse(srv.running)


if __name__ == '__main__':
    unittest.main()
