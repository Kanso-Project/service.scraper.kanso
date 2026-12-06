# -*- coding: utf-8 -*-
"""Optional pure-stdlib threaded HTTP JSON API for external programs (disabled by default)."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import urllib.parse

import kanso
from kanso.modules import control


def _parse_int(qs, key, default=None):
    raw = (qs.get(key) or [None])[0]
    if raw is None or raw == '':
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class _ScraperHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        control.log(f'HTTP: {fmt % args}', level='debug')

    def _send_json(self, status, payload):
        body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
        self.send_response(int(status))
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip('/') or '/'
        qs = urllib.parse.parse_qs(parsed.query)

        if path == '/health':
            return self._send_json(200, {'status': 'ok', **kanso.health_check()})
        if path == '/providers':
            return self._send_json(200, kanso.list_providers())
        if path in ('/scrape/torrents', '/scrape/embeds', '/scrape/all'):
            title = (qs.get('title') or [''])[0].strip()
            if not title and not (qs.get('imdb') or qs.get('mal_id')):
                return self._send_json(400, {'error': 'missing required query parameter: title (or imdb/mal_id)'})
            prov_str = (qs.get('providers') or [''])[0]
            provs = [p.strip() for p in prov_str.split(',') if p.strip()] or None
            kw = {
                'title': title,
                'episode': _parse_int(qs, 'episode', _parse_int(qs, 'ep', None)),
                'season': _parse_int(qs, 'season', 1),
                'year': (qs.get('year') or [''])[0],
                'imdb': (qs.get('imdb') or [''])[0],
                'tvdb': (qs.get('tvdb') or [''])[0],
                'mal_id': _parse_int(qs, 'mal_id', None),
                'media_type': (qs.get('media_type') or [None])[0],
            }
            if path == '/scrape/torrents':
                res = kanso.scrape_torrents(providers=provs, **kw)
                return self._send_json(200, {'count': len(res), 'sources': res})
            if path == '/scrape/embeds':
                res = kanso.scrape_embeds(providers=provs, **kw)
                return self._send_json(200, {'count': len(res), 'sources': res})
            res = kanso.scrape_all(**kw)
            return self._send_json(200, res)
        if path == '/resolve':
            url = (qs.get('url') or [''])[0].strip()
            referer = (qs.get('referer') or [None])[0]
            if not url:
                return self._send_json(400, {'error': 'missing url parameter'})
            resolved = kanso.resolve_embed(url, referer=referer)
            return self._send_json(200 if resolved else 404, {'resolved': resolved})

        return self._send_json(404, {'error': f'unknown endpoint: {path}'})

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path.rstrip('/')
        if path == '/clear_cache':
            kanso.clear_caches()
            return self._send_json(200, {'status': 'cleared'})
        return self._send_json(404, {'error': f'unknown endpoint: {path}'})


class ScraperHTTPServer:
    """Thread-safe start/stop wrapper around ThreadingHTTPServer (daemon thread)."""

    def __init__(self, host='127.0.0.1', port=5124):
        self.host = str(host or '127.0.0.1')
        self.port = int(port or 5124)
        self._server = None
        self._thread = None
        self._lock = threading.Lock()

    @property
    def running(self):
        return self._server is not None

    @property
    def bound_port(self):
        return self._server.server_address[1] if self._server is not None else self.port

    def start(self):
        with self._lock:
            if self._server is not None:
                return True
            try:
                srv = ThreadingHTTPServer((self.host, self.port), _ScraperHTTPHandler)
                srv.daemon_threads = True
                t = threading.Thread(target=srv.serve_forever, name='Kanso-ScraperHTTP', daemon=True)
                t.start()
                self._server = srv
                self._thread = t
                control.log(f'HTTP scraper API listening on http://{self.host}:{self.bound_port}', 'info')
                return True
            except Exception as e:
                control.log(f'Failed starting HTTP scraper API on {self.host}:{self.port}: {e}', 'error')
                return False

    def stop(self):
        with self._lock:
            srv = self._server
            t = self._thread
            self._server = None
            self._thread = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
