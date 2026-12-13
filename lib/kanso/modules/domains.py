# -*- coding: utf-8 -*-
"""Domain registry, query-safe URL joining, sticky alt-host fallback, and circuit breaker."""

import json
import threading
import time
import urllib.parse

from kanso.modules import control

DEFAULT_DOMAINS = {
    'nyaa': 'https://nyaa.si/',
    'nyaa_alt': 'https://nyaa-si.translate.goog/?_x_tr_sl=es&_x_tr_tl=en&_x_tr_hl=en',
    'animetosho': 'https://animetosho.net/',
    'animetosho_alt': 'https://animetosho-net.translate.goog/?_x_tr_sl=es&_x_tr_tl=en&_x_tr_hl=en',
    'nekobt': 'https://nekobt.to/api/v1',
    'seadex': 'https://seadex.moe',
    'tsukihime': 'https://api.tsukihime.org',
    'torrentio': 'https://torrentio.strem.fun',
    'bitsearch': 'https://bitsearch.eu',
    'piratebay': 'https://apibay.org',
    'anikoto': 'https://anikoto.me/',
    'anikoto_mirrors': [
        'https://anikoto.me/',
        'https://anikoto.net/',
        'https://anikototv.bz/',
    ],
    'animepahe': 'https://animepahe.pw/',
    'animepahe_alt': 'https://animepahe.pw/',
    'gogo': 'https://anitaku.com.ro/',
    'gogo_alt': 'https://anitaku.com.ro/',
    'gogo_mirrors': [
        'https://anitaku.com.ro/',
    ],
    'hianime': 'https://hianime.fm/',
    'hianime_mirrors': [
        'https://hianime.fm/',
        'https://hianime.at/',
        'https://hianime.ba/',
        'https://hianime.gy/',
        'https://hianime.lu/',
        'https://hianime.tr/',
        'https://hianimetv.bz/',
    ],
    'watchnixtoons2': 'https://www.wcostream.tv/',
}

_FAILED_MIRRORS_PROP = 'kanso.scraper.failed_mirrors'
_MIRROR_LOCK = threading.RLock()
_FAILED_MIRRORS = {}
_DEFAULT_MIRROR_COOLDOWN = 600.0


def join_url(base_url, path):
    """Join path onto base_url safely even when base_url already has query params (translate.goog)."""
    base = str(base_url or '').strip()
    rel = str(path or '').lstrip('/')
    if not base:
        return rel
    parsed = urllib.parse.urlsplit(base)
    base_path = parsed.path.rstrip('/')
    new_path = f'{base_path}/{rel}' if rel else (parsed.path or '/')
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, new_path, parsed.query, ''))


def get_domain(key, default=''):
    """Resolve active provider base URL respecting alt-host toggles."""
    if key == 'nyaa' and control.get_bool('provider.nyaaalt', False):
        return DEFAULT_DOMAINS['nyaa_alt']
    if key == 'animetosho' and control.get_bool('provider.animetoshoalt', False):
        return DEFAULT_DOMAINS['animetosho_alt']
    if key == 'animepahe' and control.get_bool('provider.animepahealt', False):
        return DEFAULT_DOMAINS['animepahe_alt']
    if key == 'gogo' and control.get_bool('provider.gogoalt', False):
        return DEFAULT_DOMAINS['gogo_alt']
    val = DEFAULT_DOMAINS.get(key)
    return val if val else default


def mark_mirror_failure(url, cooldown=None):
    if not url:
        return
    exp = time.time() + float(cooldown if cooldown is not None else _DEFAULT_MIRROR_COOLDOWN)
    with _MIRROR_LOCK:
        _FAILED_MIRRORS[str(url)] = exp
        try:
            active = {k: v for k, v in _FAILED_MIRRORS.items() if v > time.time()}
            control.set_prop(_FAILED_MIRRORS_PROP, json.dumps(active, separators=(',', ':')))
        except Exception:
            pass


def is_mirror_failed(url):
    if not url:
        return False
    now = time.time()
    with _MIRROR_LOCK:
        raw = control.get_prop(_FAILED_MIRRORS_PROP, '')
        if raw:
            parsed = control.safe_json(raw, default={})
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, (int, float)) and v > now:
                        _FAILED_MIRRORS[k] = max(float(_FAILED_MIRRORS.get(k, 0.0)), float(v))
        exp = _FAILED_MIRRORS.get(str(url), 0.0)
        if exp <= now:
            _FAILED_MIRRORS.pop(str(url), None)
            return False
        return True


def clear_mirror_failures(url=None):
    with _MIRROR_LOCK:
        if url:
            _FAILED_MIRRORS.pop(str(url), None)
        else:
            _FAILED_MIRRORS.clear()
            control.clear_prop(_FAILED_MIRRORS_PROP)


class AdaptiveCircuitBreaker:
    """Thread-safe per-provider adaptive circuit breaker."""

    def __init__(self, failure_threshold=3, base_cooldown=180.0, max_cooldown=900.0):
        self._lock = threading.RLock()
        self._threshold = int(failure_threshold)
        self._base_cooldown = float(base_cooldown)
        self._max_cooldown = float(max_cooldown)
        self._state = {}

    def is_tripped(self, provider):
        with self._lock:
            entry = self._state.get(provider)
            if not entry:
                return False
            return time.monotonic() < entry.get('open_until', 0.0)

    def record_success(self, provider):
        with self._lock:
            self._state.pop(provider, None)

    def record_failure(self, provider, status_code=None):
        with self._lock:
            entry = self._state.setdefault(provider, {'fails': 0, 'trips': 0, 'open_until': 0.0})
            entry['fails'] += 1
            if entry['fails'] >= self._threshold or status_code in (403, 520, 521, 522, 523, 524):
                entry['trips'] += 1
                cooldown = min(self._max_cooldown, self._base_cooldown * (2 ** min(entry['trips'] - 1, 3)))
                entry['open_until'] = time.monotonic() + cooldown

    def reset(self, provider=None):
        with self._lock:
            if provider:
                self._state.pop(provider, None)
            else:
                self._state.clear()

    def snapshot(self):
        now = time.monotonic()
        with self._lock:
            return {
                p: {
                    'fails': st['fails'],
                    'trips': st['trips'],
                    'tripped': now < st.get('open_until', 0.0),
                    'remaining_s': round(max(0.0, st.get('open_until', 0.0) - now), 1),
                }
                for p, st in self._state.items()
            }


circuit_breaker = AdaptiveCircuitBreaker()
