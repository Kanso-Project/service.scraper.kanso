# -*- coding: utf-8 -*-
"""Standalone embed extractors (MegaPlay + kanso_megacloud delegation + HLS/subtitle helpers).

- Domain-agnostic: never hardcodes single-domain filters on embed URLs.
- Includes 30-minute host-scoped dead-(host, mal_id, lang) session negative cache for MegaPlay.
- Delegates MegaCloud decryption directly to `kanso_megacloud` (from `service.kanso.megacloud`).
"""

import base64
import json
import os
import re
import sys
import time
import urllib.parse

from kanso.modules import control, http

_MEGAPLAY_MAL_RE = re.compile(r'/stream/mal/(\d+)/\d+/([a-z0-9_-]+)', re.I)
_DEAD_SERIES_CACHE = {}
_DEAD_SERIES_TTL_SECS = 1800.0
_DEAD_SERIES_PROP = 'kanso.megaplay.dead'


def _series_cache_key(embed_url):
    if not embed_url:
        return None
    raw = str(embed_url).strip()
    m = _MEGAPLAY_MAL_RE.search(raw)
    if not m:
        return None
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.hostname or '').strip().lower()
    if host.startswith('www.'):
        host = host[4:]
    if not host:
        return None
    return f'{host}:{m.group(1)}:{m.group(2).lower()}'


def _load_dead_series():
    now = time.time()
    raw = control.get_prop(_DEAD_SERIES_PROP, '')
    if raw:
        parsed = control.safe_json(raw, default={})
        if isinstance(parsed, dict):
            for k, exp in parsed.items():
                if (
                    isinstance(k, str)
                    and k.count(':') >= 2
                    and isinstance(exp, (int, float))
                    and exp > now
                ):
                    _DEAD_SERIES_CACHE[k] = max(float(_DEAD_SERIES_CACHE.get(k, 0.0)), float(exp))
    for k in [k for k, exp in list(_DEAD_SERIES_CACHE.items()) if exp <= now]:
        _DEAD_SERIES_CACHE.pop(k, None)


def _save_dead_series():
    now = time.time()
    active = {k: exp for k, exp in list(_DEAD_SERIES_CACHE.items()) if exp > now}
    if len(active) > 200:
        active = dict(sorted(active.items(), key=lambda kv: kv[1], reverse=True)[:200])
    if active:
        payload = json.dumps(active, separators=(',', ':'))
        if len(payload.encode('utf-8')) <= 60000:
            control.set_prop(_DEAD_SERIES_PROP, payload)
    else:
        control.clear_prop(_DEAD_SERIES_PROP)


def is_dead_megaplay_series(embed_url):
    key = _series_cache_key(embed_url)
    if not key:
        return False
    _load_dead_series()
    return _DEAD_SERIES_CACHE.get(key, 0.0) > time.time()


def mark_dead_megaplay_series(embed_url, ttl_secs=None):
    key = _series_cache_key(embed_url)
    if not key:
        return
    ttl = float(ttl_secs) if ttl_secs is not None else _DEAD_SERIES_TTL_SECS
    _DEAD_SERIES_CACHE[key] = time.time() + ttl
    _save_dead_series()


def clear_dead_megaplay_cache():
    _DEAD_SERIES_CACHE.clear()
    control.clear_prop(_DEAD_SERIES_PROP)


def _aes256_cbc_decrypt_pure(ciphertext, key, iv):
    """Try kanso_megacloud / pycryptodome / pure-Python AES-CBC fallback cleanly."""
    # Prefer kanso_megacloud's pure-Python AES if available (avoids duplicating S-box tables)
    mc = _import_kanso_megacloud()
    if mc is not None and hasattr(mc, 'aes_cbc_decrypt'):
        return mc.aes_cbc_decrypt(ciphertext, key, iv)
    try:
        from Crypto.Cipher import AES  # type: ignore
        raw = AES.new(key, AES.MODE_CBC, iv).decrypt(ciphertext)
        pad = raw[-1]
        return raw[:-pad] if 1 <= pad <= 16 else raw
    except Exception:
        return b''


def decrypt_megaplay_source(enc_data):
    key = b'i?LMTAx0Q6,:}50U' + b'\x00' * 16
    iv = b'\x00' * 16
    try:
        ct = base64.b64decode(enc_data)
        pt = _aes256_cbc_decrypt_pure(ct, key, iv)
        return pt.decode('utf-8', errors='replace') if pt else None
    except Exception:
        return None


def extract_megaplay_sources(embed_url, referer=None):
    """Extract HLS streams, subtitles, and intro/outro skip times from MegaPlay embed pages."""
    if is_dead_megaplay_series(embed_url):
        control.log(f'MegaPlay: Skipping negative-cached series URL: {embed_url}', level='debug')
        return None

    headers = {
        'User-Agent': http.DEFAULT_USER_AGENT,
        'Referer': referer or 'https://anikototv.to/',
    }
    resp = http.get(embed_url, headers=headers, timeout=10.0)
    if not resp or not resp.text:
        return None

    match = re.search(r'id="megaplay-player"[^>]*data-id="(\d+)"', resp.text, re.I)
    if not match:
        match = re.search(r'data-id="(\d+)"[^>]*data-realid=', resp.text, re.I)
    if not match:
        if getattr(resp, 'status_code', 200) in (200, 404):
            mark_dead_megaplay_series(embed_url)
        return None

    player_id = match.group(1)
    parsed = urllib.parse.urlparse(embed_url)
    base_origin = f'{parsed.scheme}://{parsed.netloc}' if parsed.scheme and parsed.netloc else 'https://megaplay.buzz'
    api_url = f'{base_origin}/stream/getSources?id={player_id}'
    api_headers = dict(headers)
    api_headers['X-Requested-With'] = 'XMLHttpRequest'
    api_resp = http.get(api_url, headers=api_headers, timeout=10.0)
    if not api_resp or not api_resp.text:
        return None

    data = api_resp.json(default={})
    if not isinstance(data, dict):
        return None
    sources = data.get('sources')
    if isinstance(sources, str) and not sources.startswith('http'):
        decrypted = decrypt_megaplay_source(sources)
        if decrypted:
            sources = control.safe_json(decrypted, default=decrypted)

    file_url = None
    if isinstance(sources, dict):
        file_url = sources.get('file') or sources.get('url')
    elif isinstance(sources, list) and sources and isinstance(sources[0], dict):
        file_url = sources[0].get('file') or sources[0].get('url')
    elif isinstance(sources, str) and sources.startswith('http'):
        file_url = sources

    if not file_url:
        return None

    return {
        'url': file_url,
        'sources': sources,
        'tracks': data.get('tracks') or [],
        'intro': data.get('intro'),
        'outro': data.get('outro'),
        'headers': {'Referer': f'{base_origin}/', 'Origin': base_origin, 'User-Agent': http.DEFAULT_USER_AGENT},
    }


def _import_kanso_megacloud():
    try:
        import kanso_megacloud
        return kanso_megacloud
    except ImportError:
        pass
    candidates = [
        control.translate_path('special://home/addons/service.kanso.megacloud/resources/lib'),
        os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'service.kanso.megacloud', 'resources', 'lib')),
    ]
    for p in candidates:
        if p and os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import kanso_megacloud
        return kanso_megacloud
    except ImportError:
        return None


def extract_megacloud_sources(embed_url, referer=None):
    """Delegate MegaCloud/Rabbitstream decryption cleanly to service.kanso.megacloud."""
    mc = _import_kanso_megacloud()
    if mc is None:
        return None
    try:
        res = mc.get_sources(embed_url, referer=referer) if hasattr(mc, 'get_sources') else mc.decrypt_embed(embed_url, referer=referer)
        return res
    except Exception as e:
        control.log(f'MegaCloud extraction failed for {embed_url}: {e}', level='debug')
        return None
