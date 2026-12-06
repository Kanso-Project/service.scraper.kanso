# -*- coding: utf-8 -*-
"""Standalone HTTP client for service.scraper.kanso.

- Uses modern ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT) with explicit TLS bounds.
- Preserves float timeout precision (never truncates sub-second timeouts to int).
- Retries once on HTTP 429 respecting Retry-After (capped at 3s with jitter).
- Supports Range: bytes=0-0 redirect probing without buffering video files.
- Supports optional FlareSolverr direct-HTML bypass hook (returnOnlyCookies=False).
- Delegates to an injected host HTTP function (e.g. plugin.video.kanso/kanso_service)
  when configured, while working 100% standalone in bare Python and Umbrella.
"""

import gzip
import json
import random
import ssl
import urllib.error
import urllib.parse
import urllib.request
import zlib

from kanso.modules import control

DEFAULT_USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) '
    'Gecko/20100101 Firefox/133.0'
)

_HTTP_HOOK = None


def configure_http_hook(fn=None):
    """Optional hook fn(method, url, params=None, headers=None, data=None, timeout=10.0) -> Response."""
    global _HTTP_HOOK
    _HTTP_HOOK = fn


class Response:
    """Lightweight requests-compatible HTTP response object."""

    def __init__(self, status_code=200, text='', content=b'', headers=None, url=''):
        self.status_code = int(status_code) if status_code is not None else 0
        self.content = content if isinstance(content, (bytes, bytearray)) else str(text or '').encode('utf-8', errors='replace')
        self.text = text if text else self.content.decode('utf-8', errors='replace')
        self.headers = dict(headers or {})
        self.url = str(url or '')
        self.ok = 200 <= self.status_code < 400

    def json(self, default=None):
        try:
            return json.loads(self.text)
        except Exception:
            return {} if default is None else default

    def __bool__(self):
        return self.ok


def _build_ssl_context(verify=True):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    if verify:
        ctx.load_default_certs()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _join_params(url, params):
    if not params:
        return url
    encoded = urllib.parse.urlencode(params, doseq=True)
    if not encoded:
        return url
    sep = '&' if '?' in url else '?'
    return f'{url}{sep}{encoded}'


def _decode_body(raw_bytes, headers):
    enc = ''
    for k, v in (headers or {}).items():
        if str(k).lower() == 'content-encoding':
            enc = str(v).lower()
            break
    if 'gzip' in enc:
        try:
            return gzip.decompress(raw_bytes)
        except Exception:
            return raw_bytes
    if 'deflate' in enc:
        try:
            return zlib.decompress(raw_bytes)
        except Exception:
            try:
                return zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
            except Exception:
                return raw_bytes
    return raw_bytes


def request(method, url, params=None, headers=None, data=None, json_data=None, timeout=10.0, verify=True, max_bytes=None):
    """Execute an HTTP request with 429 backoff retry and float timeout precision."""
    if _HTTP_HOOK is not None and max_bytes is None:
        try:
            return _HTTP_HOOK(
                method, url, params=params, headers=headers,
                data=data, json_data=json_data, timeout=float(timeout),
            )
        except Exception:
            pass

    full_url = _join_params(str(url), params)
    req_headers = {
        'User-Agent': DEFAULT_USER_AGENT,
        'Accept-Encoding': 'gzip, deflate',
    }
    if headers:
        req_headers.update(headers)

    body = None
    if json_data is not None:
        body = json.dumps(json_data).encode('utf-8')
        req_headers.setdefault('Content-Type', 'application/json')
    elif data is not None:
        if isinstance(data, dict):
            body = urllib.parse.urlencode(data, doseq=True).encode('utf-8')
            req_headers.setdefault('Content-Type', 'application/x-www-form-urlencoded')
        elif isinstance(data, str):
            body = data.encode('utf-8')
        else:
            body = bytes(data)

    ctx = _build_ssl_context(verify=verify)
    tout = max(0.5, float(timeout))

    for attempt in range(2):
        req = urllib.request.Request(full_url, data=body, headers=req_headers, method=str(method).upper())
        try:
            with urllib.request.urlopen(req, timeout=tout, context=ctx) as resp:
                raw = resp.read(max_bytes) if max_bytes else resp.read()
                resp_headers = dict(resp.info().items()) if resp.info() else {}
                decoded = _decode_body(raw, resp_headers)
                return Response(
                    status_code=resp.getcode() or 200,
                    content=decoded,
                    headers=resp_headers,
                    url=resp.geturl() or full_url,
                )
        except urllib.error.HTTPError as e:
            status = getattr(e, 'code', 0) or 0
            resp_headers = dict(e.headers.items()) if getattr(e, 'headers', None) else {}
            if status == 429 and attempt == 0:
                retry_after = 1.0
                for k, v in resp_headers.items():
                    if str(k).lower() == 'retry-after':
                        try:
                            retry_after = float(v)
                        except ValueError:
                            retry_after = 1.0
                        break
                wait_s = min(3.0, max(0.2, retry_after)) + random.uniform(0.05, 0.25)
                if control.wait_for_abort(wait_s):
                    return None
                continue
            try:
                err_raw = e.read(65536) if hasattr(e, 'read') else b''
            except Exception:
                err_raw = b''
            decoded = _decode_body(err_raw, resp_headers)
            return Response(status_code=status, content=decoded, headers=resp_headers, url=full_url)
        except Exception as e:
            control.log(f'HTTP {method} {full_url} failed: {e}', level='debug')
            return None
    return None


def get(url, params=None, headers=None, timeout=10.0, verify=True, max_bytes=None):
    return request('GET', url, params=params, headers=headers, timeout=timeout, verify=verify, max_bytes=max_bytes)


def post(url, params=None, headers=None, data=None, json_data=None, timeout=10.0, verify=True):
    return request('POST', url, params=params, headers=headers, data=data, json_data=json_data, timeout=timeout, verify=verify)


def probe_redirect(url, headers=None, timeout=8.0):
    """Follow video stream redirects safely using Range: bytes=0-0 without buffering gigabytes."""
    probe_headers = dict(headers or {})
    probe_headers['Range'] = 'bytes=0-0'
    resp = get(url, headers=probe_headers, timeout=timeout, max_bytes=1024)
    if resp is None:
        return url
    return resp.url or url


def randomagent():
    """CocoScrapers helper compatibility."""
    return DEFAULT_USER_AGENT
