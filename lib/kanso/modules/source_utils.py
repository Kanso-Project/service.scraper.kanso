# -*- coding: utf-8 -*-
"""Pure-Python title isolation, candidate scoring, release metadata parsing, and CocoScrapers formatting."""

import re
import unicodedata
import urllib.parse

_QUALITY_CAM_RE = re.compile(r'(?i)\b(cam|camrip|hdcam|hqcam|hd[\s._-]?cam|ts|hdts|hd[\s._-]?ts|telesync|tele[\s._-]?sync|pdvd|predvd|tc|hdtc|telecine|workprint)\b')
_QUALITY_SCR_RE = re.compile(r'(?i)\b(scr|screener|dvdscr|dvd[\s._-]?scr|bdscr)\b')
_QUALITY_4K_RE = re.compile(r'(?i)\b(2160p|4k|uhd)\b')
_QUALITY_1080_RE = re.compile(r'(?i)\b(1080p|1080i|fhd)\b')
_QUALITY_720_RE = re.compile(r'(?i)\b(720p|720i|hd)\b')
_QUALITY_SD_RE = re.compile(r'(?i)\b(480p|540p|576p|360p|sd|dvdrip|xvid|divx)\b')

_SIZE_RE = re.compile(r'(?i)([\d]+(?:[.,]\d+)?)\s*([kmgt]i?b|bytes?)\b')
_BRACKET_RE = re.compile(r'\[[^\]]*\]|\([^\)]*\)')
_NON_ALNUM_RE = re.compile(r'[^a-z0-9\s]+')
_SPACE_RE = re.compile(r'\s+')
_EP_STRIP_RE = re.compile(
    r'(?i)(?:\s*[-–—]\s*\d{1,4}(?:v\d+)?\b|\bs\d{1,2}e\d{1,4}\b|\bs\d{1,2}\b|'
    r'\bseason\s*\d+\b|\bep(?:isode)?\.?\s*\d+\b|\b(?:1080p|720p|2160p|480p|4k|bdrip|webrip|web-dl|hevc|x265|x264|h\.?264|h\.?265|10bit|dual[\s.-]?audio|batch|complete)\b).*$'
)
_PART_SUFFIX_RE = re.compile(r'(?i)(?:\s*[:\-–—]?\s*(?:part|cour)\s*\d+\s*)$')
_SEASON_RE = re.compile(r'(?i)(?:\bseason\s*(\d+)|\bs(\d{1,2})(?:e\d+)?\b|\b(\d+)(?:nd|rd|th)\s+season\b)')
_DERIVATIVE_PREFIX_RE = re.compile(r'(?i)^(re\s*:\s*|mini\s+|chibi\s+|sd\s+)')

_INFO_RULES = (
    ('HEVC', re.compile(r'(?i)\b(hevc|x265|h\.?265)\b')),
    ('AVC', re.compile(r'(?i)\b(avc|x264|h\.?264)\b')),
    ('AV1', re.compile(r'(?i)\bav1\b')),
    ('10-BIT', re.compile(r'(?i)\b(10[\s.-]?bit|hi10p?)\b')),
    ('HDR', re.compile(r'(?i)\b(hdr10\+?|hdr)\b')),
    ('DV', re.compile(r'(?i)\b(dolby[\s.-]?vision|dovi|\bdv\b)\b')),
    ('BLURAY', re.compile(r'(?i)\b(blu[\s.-]?ray|bdrip|bdremux|bd)\b')),
    ('WEB-DL', re.compile(r'(?i)\b(web[\s.-]?dl|webrip)\b')),
    ('DUAL-AUDIO', re.compile(r'(?i)\b(dual[\s.-]?audio|multi[\s.-]?audio)\b')),
    ('DUB', re.compile(r'(?i)\b(eng[\s.-]?dub|english[\s.-]?dub|\bdub\b|dubbed)\b')),
    ('MULTI-SUB', re.compile(r'(?i)\b(multi[\s.-]?subs?)\b')),
    ('BATCH', re.compile(r'(?i)\b(batch|complete|season\s*pack)\b')),
    ('FLAC', re.compile(r'(?i)\bflac\b')),
    ('AAC', re.compile(r'(?i)\baac\b')),
    ('OPUS', re.compile(r'(?i)\bopus\b')),
)


def _norm(text):
    if not text:
        return ''
    s = unicodedata.normalize('NFKD', str(text))
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace('&', ' and ').replace('_', ' ').replace('.', ' ')
    s = _NON_ALNUM_RE.sub(' ', s)
    return _SPACE_RE.sub(' ', s).strip()


def parse_query_titles(query):
    """Parse Kanso '(Title1)|(Title2)' or plain string queries into deduplicated title list."""
    raw = str(query or '').strip()
    if not raw:
        return []
    parts = re.findall(r'\(([^()]+)\)', raw) if '(' in raw and '|' in raw else [p.strip() for p in raw.split('|')]
    out = []
    seen = set()
    for p in parts:
        clean = p.strip().strip('()').strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            out.append(clean)
    return out


def strip_part_suffix(title):
    return _PART_SUFFIX_RE.sub('', str(title or '').strip()).strip()


def isolate_show_title(release_name):
    """Extract clean show title portion from a raw torrent/release filename."""
    s = str(release_name or '').strip()
    if not s:
        return ''
    s = _BRACKET_RE.sub(' ', s)
    s = s.replace('_', ' ').replace('.', ' ')
    s = _EP_STRIP_RE.sub('', s)
    return _SPACE_RE.sub(' ', s).strip(' -–—:|')


def expand_sequel_season_aliases(titles, season=None):
    """Generate season-numbered aliases for arc-subtitled sequels (e.g. 'Show: Arc' -> 'Show Season 2', 'Show S02')."""
    base_list = list(titles or [])
    out = []
    seen = set()

    def _add(val):
        v = str(val or '').strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)

    for t in base_list:
        _add(t)
        stripped = strip_part_suffix(t)
        if stripped != t:
            _add(stripped)
        if ':' in t:
            prefix = t.split(':', 1)[0].strip()
            if len(prefix) >= 3:
                _add(prefix)
                if season and str(season).isdigit() and int(season) > 1:
                    s_int = int(season)
                    _add(f'{prefix} Season {s_int}')
                    _add(f'{prefix} S{s_int:02d}')
    if season and str(season).isdigit() and int(season) > 1:
        s_int = int(season)
        for t in list(base_list):
            if not _SEASON_RE.search(t):
                _add(f'{t} Season {s_int}')
                _add(f'{t} S{s_int:02d}')
    return out


def score_title_candidate(release_name, target_titles):
    """Score a release/candidate title against target show title(s).

    Contract (Kanso Title Isolation Invariant):
      - Exact normalized title match scores >= 140
      - Derivative titles (e.g., 'Re:Monster' matching 'Monster') score <= 40
    """
    if isinstance(target_titles, str):
        targets = parse_query_titles(target_titles) or [target_titles]
    else:
        targets = [str(t) for t in (target_titles or []) if t]
    if not targets:
        return 0

    raw_rel = str(release_name or '').strip()
    isolated = isolate_show_title(raw_rel)
    iso_norm = _norm(isolated)
    if not iso_norm:
        return 0

    best = 0
    for target in targets:
        t_norm = _norm(target)
        if not t_norm:
            continue

        # Guard derivative prefixes like "Re:Monster" vs "Monster"
        if _DERIVATIVE_PREFIX_RE.match(isolated) and not _DERIVATIVE_PREFIX_RE.match(target):
            best = max(best, 20)
            continue

        if iso_norm == t_norm:
            best = max(best, 160)
            continue

        # Check colon/prefix derivative mismatch (e.g. "re monster" vs "monster")
        iso_tokens = iso_norm.split()
        t_tokens = t_norm.split()
        if iso_tokens == t_tokens:
            best = max(best, 160)
            continue

        if len(t_tokens) == 1 and len(iso_tokens) > 1:
            # Single-word target (e.g., "Monster"): reject prefix-prepended derivatives ("re monster")
            if iso_tokens[0] != t_tokens[0]:
                best = max(best, 25)
                continue

        t_set = set(t_tokens)
        iso_set = set(iso_tokens)
        overlap = len(t_set & iso_set)
        if not overlap:
            continue

        # Penalize extra leading tokens that change show identity (e.g. "re monster" for "monster")
        if iso_tokens[0] != t_tokens[0] and iso_tokens[0] not in t_set:
            if len(t_tokens) <= 2:
                best = max(best, 30)
                continue

        recall = overlap / len(t_set)
        precision = overlap / len(iso_set)
        f1 = (2 * recall * precision) / (recall + precision)
        score = int(round(f1 * 135))
        if iso_norm.startswith(t_norm + ' '):
            score = max(score, 120 if recall >= 0.99 else score)
        best = max(best, score)

    return best


def get_quality(release_name):
    """Return normalized quality bucket: 'CAM', 'SCR', '4K', '1080p', '720p', or 'SD'."""
    s = str(release_name or '')
    if _QUALITY_CAM_RE.search(s):
        return 'CAM'
    if _QUALITY_SCR_RE.search(s):
        return 'SCR'
    if _QUALITY_4K_RE.search(s):
        return '4K'
    if _QUALITY_1080_RE.search(s):
        return '1080p'
    if _QUALITY_720_RE.search(s):
        return '720p'
    if _QUALITY_SD_RE.search(s):
        return 'SD'
    return 'SD'


def get_info(release_name):
    """Extract release metadata tags (codec, audio, HDR, Dual-Audio, Batch, etc.)."""
    s = str(release_name or '')
    tags = []
    for label, pattern in _INFO_RULES:
        if pattern.search(s):
            tags.append(label)
    return tags


def parse_size_bytes(size_val):
    """Parse byte count or human-readable size string ('1.4 GiB', '420 MB') into integer bytes."""
    if size_val is None:
        return 0
    if isinstance(size_val, (int, float)):
        return max(0, int(size_val))
    s = str(size_val).strip()
    if s.isdigit():
        return int(s)
    m = _SIZE_RE.search(s)
    if not m:
        return 0
    num = float(m.group(1).replace(',', '.'))
    unit = m.group(2).lower()
    mult = {
        'b': 1, 'byte': 1, 'bytes': 1,
        'kb': 1000, 'kib': 1024,
        'mb': 1000 ** 2, 'mib': 1024 ** 2,
        'gb': 1000 ** 3, 'gib': 1024 ** 3,
        'tb': 1000 ** 4, 'tib': 1024 ** 4,
    }.get(unit, 1)
    return int(num * mult)


def format_size(num_bytes):
    """Format byte count into human-readable string (e.g. '1.42 GB')."""
    val = float(max(0, int(num_bytes or 0)))
    if val <= 0:
        return 'NA'
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if val < 1024.0 or unit == 'TB':
            return f'{val:.2f} {unit}' if unit not in ('B', 'KB') else f'{val:.0f} {unit}'
        val /= 1024.0
    return 'NA'


def bytes_to_gb(num_bytes):
    val = max(0, int(num_bytes or 0))
    return round(val / (1024.0 ** 3), 2) if val else 0.0


def build_magnet(info_hash, display_name=''):
    h = str(info_hash or '').strip().lower()
    if not h:
        return ''
    if display_name:
        dn = urllib.parse.quote_plus(str(display_name))
        return f'magnet:?xt=urn:btih:{h}&dn={dn}'
    return f'magnet:?xt=urn:btih:{h}'


def to_coco_torrent_item(
    raw_item,
    provider_name,
    package=None,
    episode_start=None,
    episode_end=None,
    last_season=None,
    name_info=None,
    quality=None,
    info_tags=None,
    true_size=False,
):
    """Convert a Kanso raw torrent dict into a CocoScrapers / Umbrella-compatible source dict."""
    info_hash = str(raw_item.get('hash') or '').strip().lower()
    name = str(raw_item.get('release_title') or raw_item.get('name') or '').strip()
    magnet = str(raw_item.get('magnet') or raw_item.get('url') or '')
    if not magnet.startswith('magnet:') and info_hash:
        magnet = build_magnet(info_hash, name)
    size_bytes = parse_size_bytes(raw_item.get('size_bytes') or raw_item.get('size'))
    size_gb = bytes_to_gb(size_bytes)
    size_str = format_size(size_bytes) if size_bytes else str(raw_item.get('size') or 'NA')
    qual = str(quality or raw_item.get('quality') or get_quality(name))
    tags = list(info_tags if info_tags is not None else (raw_item.get('info') or get_info(name)))
    if size_str and size_str != 'NA' and size_str not in tags:
        tags.insert(0, size_str)
    seeders = int(raw_item.get('seeders') or raw_item.get('seeders_count') or 0)
    resolved_name_info = str(name_info) if name_info else '.'.join(str(t).lower() for t in tags)

    item = {
        'source': 'torrent',
        'language': 'en',
        'direct': False,
        'debridonly': True,
        'provider': str(provider_name),
        'hash': info_hash,
        'url': magnet,
        'name': name,
        'name_info': resolved_name_info,
        'quality': qual,
        'info': ' | '.join(str(t) for t in tags),
        'size': size_gb,
        'seeders': seeders,
    }
    if true_size or raw_item.get('true_size'):
        item['true_size'] = True
    if package:
        item['package'] = package
        if episode_start is not None and int(episode_start) > 0:
            item['episode_start'] = int(episode_start)
        if episode_end is not None and int(episode_end) > 0:
            item['episode_end'] = int(episode_end)
        if last_season is not None and int(last_season) > 0:
            item['last_season'] = int(last_season)
    return item


def to_coco_direct_item(embed_item, provider_name, umbrella_passthrough=False):
    """Convert a Kanso embed source dict into a CocoScrapers/Umbrella direct source dict."""
    url = str(embed_item.get('url') or '').strip()
    headers = embed_item.get('headers')
    if url and isinstance(headers, dict) and headers and '|' not in url:
        hdr_qs = urllib.parse.urlencode(headers)
        url = f'{url}|{hdr_qs}'
    name = str(embed_item.get('release_title') or embed_item.get('server') or provider_name)
    quality = str(embed_item.get('quality') or get_quality(name))
    info_tags = list(embed_item.get('info') or [])
    lang = str(embed_item.get('lang') or 'sub').upper()
    if lang and lang not in info_tags:
        info_tags.append(lang)
    item = {
        'source': str(embed_item.get('server') or provider_name),
        'language': 'en',
        'direct': True,
        'debridonly': False,
        'provider': str(provider_name),
        'url': url,
        'name': name,
        'name_info': '.'.join(str(t).lower() for t in info_tags),
        'quality': quality,
        'info': ' | '.join(str(t) for t in info_tags),
        'size': 0,
    }
    if umbrella_passthrough:
        item['local'] = True
    return item
