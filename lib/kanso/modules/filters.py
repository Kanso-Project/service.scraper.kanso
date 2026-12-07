# -*- coding: utf-8 -*-
"""Movie/TV release filtering, season/show pack matching & metadata parsing for Kanso Scrapers.

Pure Python stdlib (zero bs4, zero third-party deps). Used for non-anime third-party
queries so Kanso's native and Umbrella anime results are never hindered.
"""

import re
import string
import unicodedata

_PRINTABLE = set(string.printable)

_UNWANTED_PREFIXES = (
    'www.', '[www.', 'http://', 'https://',
    'torrenting.com', 'torrenting.org', 'torrentgalaxy',
    'rarbg', 'rartv', 'yts.mx', 'yts.lt', 'yts.ag', 'yts.am',
    'eztv', 'ettv', 'tgx', '1337x', 'uindex', 'bitsearch',
    'tamilmv', 'tamilrockers', '1tamilmv', '1tamilblasters',
    'movierulz', 'filmyzilla', 'vegamovies', 'hdhub4u', 'mkvcinemas',
)

# CocoScrapers-grade undesirable tokens matched on dotted `.name_info.`
UNDESIRABLES = (
    '.cam.', '.camrip.', '.hdcam.', '.hd.cam.', '.hqcam.', '.cam.rip.', '.dvdcam.', '.dvd.cam.',
    '.ts.', '.hdts.', '.hd.ts.', '.telesync.', '.tele.sync.', '.pdvd.', '.pre.dvd.', '.predvd.', '.dvdts.', '.tsrip.',
    '.tc.', '.hdtc.', '.hd.tc.', '.hctc.', '.hc.tc.', '.telecine.', '.tele.cine.',
    '.hq.pre.', '.pre.', '.wp.', '.workprint.', '.work.print.',
    '.scr.', '.screener.', '.dvdscr.', '.dvd.scr.', '.bdscr.', '.r5.', '.r6.',
    '.hc.', '.korsub.', '.kor.sub.', '.hardsub.', '.hardcoded.',
    '.sample.', '.trailer.', '.teaser.', '.extras.', '.extras.only.', '.bonus.', '.bonus.disc.', '.featurette.',
    '.deleted.scenes.', '.behind.the.scenes.', '.making.of.', '.recap.',
    '.soundtrack.', '.ost.', '.subpack.', '.subs.only.', '.subtitle.only.', '.nfo.',
    '.audiobook.', '.cbr.', '.cbz.', '.exe.',
    '.fake.', '.passwd.', '.password.', '.xxx.', '.porn.',
    '.1xbet.', '.bet365.', '.betwin.', '.melbet.', '.mostbet.', '.slot.', '.casino.',
    '.rifftrax.', '.fanedit.', '.fan.edit.', '.tribute.', '.parody.',
    '.vhsrip.', '.tvrip.', '.hdtvrip.', '.web.dlrip.', '.webdlrip.', '.line.audio.', '.mic.', '.micdub.', '.camaudio.',
    '.3d.', '.hsbs.', '.sbs.', '.half.sbs.', '.hou.', '.half.ou.',
    # CocoScrapers known foreign dub / junk release groups
    '.alexfilm.', '.amedia.', '.baibako.', '.bigsinema.', '.casstudio.tv.', '.coldfilm.',
    '.courage.bambey.', '.dilnix.', '.dutchreleaseteam.', '.empire.minutemen.', '.eniahd.',
    '.exkinoray.', '.gears.media.', '.gearsmedia.', '.good.people.', '.gostfilm.',
    '.hamsterstudio.', '.hdrezka.', '.hurtom.', '.idea.film.', '.ideafilm.', '.jaskier.',
    '.kerob.', '.kinokopilka.', '.kravec.', '.kuraj.bambey.', '.lakefilm.', '.lostfilm.',
    '.megapeer.', '.minutemen.empire.', '.newstudio.', '.omskbird.', '.paravozik.',
    '.profix.media.', '.sunshinestudio.', '.tumbler.studio.', '.ultradox.', '.viruseproject.',
    '.vostfr.', '.vo.stfr.', '.wish666.',
)

_ALWAYS_DROP_DUBS_SUBS = (
    '.dublado.', '.dubbed.', '.pldub.', '.bengali.dub.',
    '.subita.', '.subfrench.', '.subspanish.', '.subtitula.', '.swesub.', '.nl.subs.',
    '.truefrench.', '.vff.', '.vfq.', '.vf2.', '.vfi.', '.truespanish.', '.dual.lat.', '.latino.',
)

_NON_LATIN_SCRIPT_RE = re.compile(r'[\u0400-\u04ff\u0600-\u06ff\u0900-\u097f\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]')
_ENGLISH_FLAG_EMOJIS = ('🇬🇧', '🇺🇸')
_FOREIGN_FLAG_EMOJIS = (
    '🇷🇺', '🇫🇷', '🇪🇸', '🇮🇹', '🇩🇪', '🇵🇱', '🇧🇷', '🇵🇹', '🇲🇽', '🇺🇦',
    '🇮🇳', '🇹🇷', '🇳🇱', '🇨🇿', '🇭🇺', '🇷🇴', '🇬🇷', '🇸🇪', '🇳🇴', '🇩🇰',
    '🇫🇮', '🇰🇷', '🇨🇳', '🇹🇼', '🇯🇵', '🇻🇳', '🇹🇭', '🇮🇩', '🇸🇦', '🇮🇱',
)

_FOREIGN_LANG_TOKENS = (
    '.rus.', '.russian.', '.ita.', '.italian.',
    '.spa.', '.spanish.', '.esp.', '.castellano.', '.latino.', '.lat.',
    '.fre.', '.french.', '.truefrench.', '.vff.', '.vfq.', '.vf2.', '.vfi.', '.subfrench.',
    '.ger.', '.german.', '.deu.', '.deutsch.',
    '.pol.', '.polish.', '.pl.',
    '.por.', '.portuguese.', '.pt.br.', '.ptbr.', '.dublado.', '.nacional.',
    '.hin.', '.hindi.', '.tam.', '.tamil.', '.tel.', '.telugu.', '.mal.', '.malayalam.', '.kan.', '.kannada.', '.ben.', '.bengali.', '.pun.', '.punjabi.', '.marathi.',
    '.tur.', '.turkish.', '.ara.', '.arabic.', '.heb.', '.hebrew.',
    '.kor.', '.korean.', '.chi.', '.chinese.', '.mandarin.', '.cantonese.',
    '.dut.', '.dutch.', '.nl.', '.swe.', '.swedish.', '.nor.', '.norwegian.', '.dan.', '.danish.', '.fin.', '.finnish.',
    '.cze.', '.czech.', '.hun.', '.hungarian.', '.rum.', '.romanian.', '.gre.', '.greek.', '.ukr.', '.ukrainian.',
    '.ind.', '.indonesian.', '.vie.', '.vietnamese.', '.tha.', '.thai.', '.persian.', '.farsi.',
    '.jpn.', '.japanese.',
)

_ENGLISH_OR_MULTI_TOKENS = (
    '.eng.', '.english.', '.multi.', '.multisub.', '.dual.', '.dual.audio.', '.dualaudio.',
)

_TV_MARKER_RE = re.compile(
    r'(?i)(?:\.s\d{1,2}e\d{1,3}\.|\.\d{1,2}x\d{1,3}\.|\.s\d{1,2}\.|\.season\.?\d{1,2}\.|\.complete\.series\.|\.all\.seasons\.)'
)
_SINGLE_EP_RE = re.compile(r'(?i)(?:\.s(\d{1,2})e(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b)')
_EP_RANGE_RE = re.compile(
    r'(?i)\.s(\d{1,2})(?:\.)?e(\d{1,3})(?:[-~]e?(\d{1,3})|\.to\.e?(\d{1,3})|\.thru\.e?(\d{1,3})|e(\d{1,3}))\.'
)
_SEASON_EP_RANGE_RE = re.compile(
    r'(?i)\.(?:s(\d{1,2})|season\.?(\d{1,2}))\.(?:ep(?:isodes?)?\.?)?(\d{1,2})[-~](\d{1,2})\.'
)
_MULTI_SEASON_RE = re.compile(
    r'(?i)(?:\.s0?1(?:\.to\.|\.thru\.|-|~|\.)s?0?(\d{1,2})\.|\.seasons?\.?0?1(?:\.to\.|\.thru\.|-|~)0?(\d{1,2})\.)'
)
_ANY_SEASON_NUM_RE = re.compile(r'(?i)(?:\.s(\d{1,2})(?:\.|e\d)|\.season\.?(\d{1,2})\.)')
_SHOW_COMPLETE_KEYWORDS = (
    '.complete.series.', '.complete.collection.', '.complete.boxset.', '.complete.box.set.',
    '.all.seasons.', '.full.series.', '.total.series.', '.the.complete.series.',
    '.complete.tv.series.', '.entire.series.',
)
_SEASON_PACK_STOPWORDS = (
    'complete', 'season', 'seasons', 'series', 'pack', 'batch', 'bluray', 'blu-ray',
    'bdrip', 'bdremux', 'remux', 'web-dl', 'webdl', 'webrip', 'hdtv', 'dvdrip',
    '1080p', '2160p', '720p', '480p', '4k', 'uhd', 'x264', 'x265', 'h264', 'h265',
    'hevc', 'avc', 'av1', '10bit', 'hdr', 'dv', 'nf', 'amzn', 'dsnp', 'hmax', 'atvp',
)


def normalize(title):
    """Strip Unicode accents/diacritics to clean ASCII text."""
    try:
        text = str(title or '')
        return ''.join(c for c in unicodedata.normalize('NFKD', text) if unicodedata.category(c) != 'Mn')
    except Exception:
        return str(title or '')


def strip_non_ascii(text):
    try:
        s = ''.join(ch for ch in normalize(text) if ch in _PRINTABLE)
        return s.encode('ascii', errors='ignore').decode('ascii', errors='ignore')
    except Exception:
        return str(text or '')


def clean_title(title):
    """CocoScrapers cleantitle.get() equivalent: lowercase alphanumeric key."""
    if not title:
        return ''
    s = normalize(title)
    s = re.sub(r'(&#[0-9]+)([^;^0-9]+)', r'\1;\2', s)
    s = re.sub(r'&#(\d+);', '', s).lower()
    s = s.replace('&quot;', '"').replace('&amp;', '&').replace('&nbsp;', '')
    s = s.replace('&', 'and')
    s = re.sub(r'\([^\d]*(\d+)[^\d]*\)', '', s)
    s = re.sub(r'[<\[{].*?[}\]>]|[^\w0-9]|[_]', '', s)
    return s


def clean_title_simple(title):
    """CocoScrapers cleantitle.get_simple() equivalent (strips 4-digit years and punctuation)."""
    if not title:
        return ''
    s = normalize(title).lower()
    s = re.sub(r'(&#[0-9]+)([^;^0-9]+)', r'\1;\2', s)
    s = re.sub(r'&#(\d+);', '', s)
    s = re.sub(r'\b(19|20)\d{2}\b', '', s)
    s = s.replace('&quot;', '"').replace('&amp;', '&').replace('&nbsp;', '')
    s = s.replace('&', 'and')
    s = re.sub(r'<.*?>', '', s)
    s = re.sub(r'[\n()[\]{}:;–\-"\'!_.?~$@/\s]+', '', s)
    return s


def clean_name(release_title):
    """CocoScrapers source_utils.clean_name(): strip site prefixes, leading brackets, non-ASCII."""
    s = str(release_title or '').strip()
    if not s:
        return ''
    s = re.sub(r'【.*?】', '', s)
    s = strip_non_ascii(s).lstrip('+.-:/ ').replace(' ', '.')
    low = s.lower()
    if low.startswith('rifftrax'):
        return s
    # Strip leading [Site], www.site.tld, or explicit .com/.org/.net site prefixes (never 2-letter English words like .in/.to/.me/.br)
    for _ in range(3):
        prev = s
        s = re.sub(r'^\[[^\]]{1,40}\][\s._-]*', '', s)
        s = re.sub(r'^(?:https?://)?www\.[a-z0-9.-]+\.[a-z]{2,6}[\s._-]+', '', s, flags=re.I)
        s = re.sub(r'^[a-z0-9-]+\.(?:com|org|net|xyz|info)[\s._-]+', '', s, flags=re.I)
        low = s.lower()
        for prefix in _UNWANTED_PREFIXES:
            if low.startswith(prefix):
                rest = s[len(prefix):]
                if not rest or rest[0] in ' ._-:/+])':
                    s = rest.lstrip('+.-:/_ ')
                    low = s.lower()
        s = s.lstrip('.-[](){}:/_+ ')
        if s == prev:
            break
    return s


def release_title_format(release_title):
    """Canonical CocoScrapers `.dot.formatted.` release title string."""
    s = normalize(release_title).lower().replace("'", '').strip('.')
    s = re.sub(r'[^a-z0-9-~]+', '.', s)
    s = s.replace('.-.', '-').replace('-.', '-').replace('.-', '-').replace('--', '-')
    s = re.sub(r'\.+', '.', s).strip('.')
    return f'.{s}.' if s else '..'


def aliases_to_array(aliases, filter_countries=None):
    """Normalize Umbrella/CocoScrapers alias list (list of dicts, list of strings, or string repr)."""
    out = []
    if not aliases:
        return out
    items = aliases
    if isinstance(aliases, str):
        try:
            import ast
            parsed = ast.literal_eval(aliases)
            items = parsed if isinstance(parsed, (list, tuple)) else [aliases]
        except Exception:
            items = [aliases]
    seen = set()
    for a in items:
        val = ''
        if isinstance(a, dict):
            if filter_countries and a.get('country') not in filter_countries:
                continue
            val = str(a.get('title') or '').strip()
        elif isinstance(a, str):
            val = a.strip()
        if val and val.lower() not in seen:
            seen.add(val.lower())
            out.append(val)
    return out


def _candidate_title_keys(title, aliases=None):
    """Build exact normalized title keys from primary title + explicit aliases (never colon-prefix!)."""
    raw = [str(title or '').strip()] + aliases_to_array(aliases)
    keys = set()
    for t in raw:
        if not t:
            continue
        t_clean = t.replace('&', 'and').replace('Special Victims Unit', 'SVU').replace('/', ' ').replace('$', 's')
        k1 = clean_title(t_clean)
        k2 = clean_title_simple(t_clean)
        if k1:
            keys.add(k1)
        if k2:
            keys.add(k2)
        # Also allow colon/dash replaced or "Marvel Studios'" / possessive-stripped variant if explicitly in alias
        no_the = re.sub(r'^the\s+', '', t_clean, flags=re.I)
        if no_the != t_clean:
            k3 = clean_title(no_the)
            if k3:
                keys.add(k3)
    return keys


def _extract_title_before_marker(dot_title, marker_pattern):
    m = re.search(marker_pattern, dot_title, flags=re.I)
    if not m:
        return None
    return dot_title[:m.start()].strip('.')


def _match_prefix_to_keys(prefix, title_keys, year=''):
    """Verify release title prefix strictly matches one of the target title keys (or title+year)."""
    if not prefix or not title_keys:
        return False
    p_key = clean_title(prefix)
    p_simple = clean_title_simple(prefix)
    if p_key in title_keys or p_simple in title_keys:
        return True
    # Also handle prefix with trailing year or year-range (e.g., "Breaking.Bad.2008" or "Breaking.Bad.2008-2013")
    if year and str(year).isdigit():
        y = str(year)
        if p_key.endswith(y) and p_key[:-len(y)] in title_keys:
            return True
    p_no_yr = re.sub(r'(?:19|20)\d{2}(?:-(?:19|20)\d{2})?$', '', prefix.strip('.')).strip('.')
    if p_no_yr and p_no_yr != prefix.strip('.'):
        if clean_title(p_no_yr) in title_keys or clean_title_simple(p_no_yr) in title_keys:
            return True
    # Strip trailing country tag like ".us" or ".uk"
    for suffix in ('us', 'uk', 'au', 'ca'):
        if p_key.endswith(suffix) and len(p_key) > len(suffix) + 2 and p_key[:-len(suffix)] in title_keys:
            return True
    return False


def check_title(title, aliases, release_title, hdlr, year='', years=None, airdate=None):
    """CocoScrapers-grade single Movie or TV Episode title + year/episode verification.

    - Movies (`hdlr == year` or `years` provided):
        * Rejects TV episode / season pack releases (`S01E01`, `Season 1`, `1x01`).
        * Requires year match within `years` (`[y-1, y, y+1]`) if year is known.
        * Requires exact cleaned title prefix before the year/quality marker to match `title` or `aliases`.
    - TV Episodes (`hdlr == 'S01E01'`):
        * Rejects multi-episode ranges (`S01E01-E08`, `S01E01-08`, `S01E01E02`).
        * Matches exact `SxxExx` / `NxNN` / optional `airdate` (`YYYY.MM.DD`).
        * Requires exact cleaned title prefix before episode marker to match `title` or `aliases`.
    """
    if not title or not release_title:
        return False

    cleaned = clean_name(release_title)
    dot = release_title_format(cleaned)
    title_keys = _candidate_title_keys(title, aliases)
    if not title_keys:
        return False

    hdlr_str = str(hdlr or '').strip()
    is_episode = bool(re.fullmatch(r'(?i)s\d{1,2}e\d{1,3}', hdlr_str))

    if is_episode:
        # Reject episode ranges & season packs during single-episode scraping
        if _EP_RANGE_RE.search(dot) or _SEASON_EP_RANGE_RE.search(dot) or _MULTI_SEASON_RE.search(dot):
            return False

        m_ep = re.fullmatch(r'(?i)s(\d{1,2})e(\d{1,3})', hdlr_str)
        s_int = int(m_ep.group(1))
        e_int = int(m_ep.group(2))
        s2 = f'{s_int:02d}'
        e2 = f'{e_int:02d}'

        ep_patterns = [
            rf'\.s0?{s_int}e0?{e_int}\.',
            rf'\.s{s2}\.e{e2}\.',
            rf'\.{s_int}x{e2}\.',
            rf'\.{s2}x{e2}\.',
        ]
        if airdate:
            ad = re.sub(r'[^0-9]+', '.', str(airdate).strip()).strip('.')
            if ad:
                ep_patterns.append(rf'\.{re.escape(ad)}\.')

        for pat in ep_patterns:
            prefix = _extract_title_before_marker(dot, pat)
            if prefix is not None:
                # Reject dual-episode markers immediately following (e.g. .s01e01-02. or .s01e01e02.)
                if re.search(rf'(?i)\.s0?{s_int}e0?{e_int}(?:[-~]e?\d+|e\d+)', dot):
                    return False
                if _match_prefix_to_keys(prefix, title_keys, year=year):
                    return True
        return False

    # Movie check
    if _TV_MARKER_RE.search(dot):
        return False

    year_list = []
    if years:
        year_list = [str(y) for y in years if str(y).isdigit()]
    elif year and str(year).isdigit():
        yi = int(year)
        year_list = [str(yi), str(yi - 1), str(yi + 1)]

    if year_list:
        for y in year_list:
            prefix = _extract_title_before_marker(dot, rf'\.{re.escape(y)}\.')
            if prefix is not None and _match_prefix_to_keys(prefix, title_keys, year=y):
                return True
        # Also allow releases where title is immediately followed by quality/source token ONLY when no conflicting 4-digit year exists
        other_years = re.findall(r'\.((?:19|20)\d{2})\.', dot)
        if other_years:
            # Explicit year in release did NOT match allowed year window -> reject (e.g. Spider-Man 2002 vs 2026)
            return False
        m_q = re.search(
            r'\.(?:2160p|1080p|720p|480p|4k|uhd|bluray|blu-ray|bdrip|bdremux|remux|web-dl|webdl|webrip|hdrip|dvdrip|hdcam|cam|hdts|ts|telesync|scr|dvdscr)\.',
            dot,
        )
        if m_q:
            prefix = dot[:m_q.start()].strip('.')
            if _match_prefix_to_keys(prefix, title_keys):
                return True
        return False

    # No year available: match prefix before quality/source marker
    m_q = re.search(
        r'\.(?:2160p|1080p|720p|480p|4k|uhd|bluray|blu-ray|bdrip|bdremux|remux|web-dl|webdl|webrip|hdrip|dvdrip|hdcam|cam|hdts|ts|telesync|scr|dvdscr)\.',
        dot,
    )
    prefix = dot[:m_q.start()].strip('.') if m_q else dot.strip('.')
    return _match_prefix_to_keys(prefix, title_keys)


def filter_season_pack(show_title, aliases, year, season, release_title):
    """CocoScrapers-compatible season pack matcher.

    Returns: `(valid: bool, episode_start: int, episode_end: int)`
      - Full season pack -> `(True, 0, 0)`
      - Partial season pack (e.g. `S01E01-E07`) -> `(True, 1, 7)`
      - Single episode, wrong season, or multi-season show pack -> `(False, 0, 0)`
    """
    if not show_title or not release_title or not season or not str(season).isdigit():
        return False, 0, 0

    s_int = int(season)
    s2 = f'{s_int:02d}'
    cleaned = clean_name(release_title)
    dot = release_title_format(cleaned)
    title_keys = _candidate_title_keys(show_title, aliases)
    if not title_keys:
        return False, 0, 0

    # Reject multi-season show packs (S01-S05, Seasons 1-5, Complete Series)
    if _MULTI_SEASON_RE.search(dot):
        return False, 0, 0
    if any(kw in dot for kw in _SHOW_COMPLETE_KEYWORDS):
        return False, 0, 0
    if re.search(r'(?i)\.s\d{1,2}[-~]s?\d{1,2}\.', dot) or re.search(r'(?i)\.seasons?\.?\d{1,2}[-~]\d{1,2}\.', dot):
        return False, 0, 0
    if re.search(r'(?i)\.s\d{1,2}\.(?:to|thru)\.s?\d{1,2}\.', dot):
        return False, 0, 0

    # 1. Partial season pack with episode range (e.g. Breaking.Bad.S01E01-E07.1080p)
    m_range = _EP_RANGE_RE.search(dot)
    if m_range:
        if int(m_range.group(1)) != s_int:
            return False, 0, 0
        ep_start = int(m_range.group(2))
        ep_end_str = m_range.group(3) or m_range.group(4) or m_range.group(5) or m_range.group(6)
        ep_end = int(ep_end_str) if ep_end_str else 0
        prefix = dot[:m_range.start()].strip('.')
        if ep_end > ep_start and _match_prefix_to_keys(prefix, title_keys, year=year):
            return True, ep_start, ep_end
        return False, 0, 0

    m_srange = _SEASON_EP_RANGE_RE.search(dot)
    if m_srange:
        found_s = int(m_srange.group(1) or m_srange.group(2))
        if found_s != s_int:
            return False, 0, 0
        ep_start = int(m_srange.group(3))
        ep_end = int(m_srange.group(4))
        prefix = dot[:m_srange.start()].strip('.')
        if ep_end > ep_start and _match_prefix_to_keys(prefix, title_keys, year=year):
            return True, ep_start, ep_end
        return False, 0, 0

    # 2. Reject single episodes (e.g. .s01e01. or .1x01.)
    if _SINGLE_EP_RE.search(dot):
        return False, 0, 0

    # 3. Check all season markers present in release (reject if another season number appears)
    found_seasons = set()
    for ms in _ANY_SEASON_NUM_RE.finditer(dot):
        val = ms.group(1) or ms.group(2)
        if val and val.isdigit():
            found_seasons.add(int(val))
    if found_seasons and found_seasons != {s_int}:
        return False, 0, 0

    # 4. Match exact season pack markers: .s01. / .s1. / .season.1. / .season.01. / .season1. / .season01.
    season_patterns = [
        rf'\.s{s2}\.',
        rf'\.s{s_int}\.',
        rf'\.season\.{s2}\.',
        rf'\.season\.{s_int}\.',
        rf'\.season{s2}\.',
        rf'\.season{s_int}\.',
    ]
    for pat in season_patterns:
        prefix = _extract_title_before_marker(dot, pat)
        if prefix is not None and _match_prefix_to_keys(prefix, title_keys, year=year):
            return True, 0, 0

    return False, 0, 0


def filter_show_pack(show_title, aliases, imdb, year, season, release_title, total_seasons=None):
    """CocoScrapers-compatible complete-series / multi-season show pack matcher.

    Returns: `(valid: bool, last_season: int)`
    """
    if not show_title or not release_title:
        return False, 0

    s_int = int(season) if season and str(season).isdigit() else 1
    tot_int = int(total_seasons) if total_seasons and str(total_seasons).isdigit() else max(s_int, 1)
    cleaned = clean_name(release_title)
    dot = release_title_format(cleaned)
    title_keys = _candidate_title_keys(show_title, aliases)
    if not title_keys:
        return False, 0

    # Reject single episodes
    if _SINGLE_EP_RE.search(dot) or _EP_RANGE_RE.search(dot):
        return False, 0

    # 1. Explicit multi-season range: S01-S05, S1-S5, S01-05, S01.to.S05, S01.thru.S05, S01~S05, Season(s) 1-5
    range_patterns = [
        r'\.s0?1(?:\.to\.|\.thru\.|-|~|\.)s?0?(\d{1,2})\.',
        r'\.seasons?\.?0?1(?:\.to\.|\.thru\.|-|~)0?(\d{1,2})\.',
        r'\.(?:complete\.|all\.)?0?1(?:\.to\.|\.thru\.|-|~)0?(\d{1,2})\.',
    ]
    for pat in range_patterns:
        m = re.search(pat, dot, flags=re.I)
        if m:
            last_s = int(m.group(1))
            if last_s < 2 or last_s < s_int:
                return False, 0
            if total_seasons and last_s > tot_int + 1:
                return False, 0
            prefix = dot[:m.start()].strip('.')
            # Also strip trailing ".complete" / ".the.complete" / ".seasons" from prefix if present
            prefix_clean = re.sub(r'(?i)\.(?:the\.)?(?:complete|all|full)(?:\.series|\.seasons?)?$', '', prefix)
            if _match_prefix_to_keys(prefix, title_keys, year=year) or _match_prefix_to_keys(prefix_clean, title_keys, year=year):
                return True, min(last_s, tot_int) if total_seasons else last_s

    # 2. Complete series keywords (without single-season-only marker like .s02.)
    for kw in _SHOW_COMPLETE_KEYWORDS:
        idx = dot.find(kw)
        if idx != -1:
            # Reject if a single season marker is present (e.g. "Season 1 Complete")
            if _ANY_SEASON_NUM_RE.search(dot):
                continue
            prefix = dot[:idx].strip('.')
            prefix_clean = re.sub(r'(?i)\.the$', '', prefix)
            if _match_prefix_to_keys(prefix, title_keys, year=year) or _match_prefix_to_keys(prefix_clean, title_keys, year=year):
                return True, tot_int

    # 3. "<Title>.Complete.<quality/year>" with NO single-season marker
    m_comp = re.search(r'\.(?:the\.)?complete\.', dot)
    if m_comp and not _ANY_SEASON_NUM_RE.search(dot):
        prefix = dot[:m_comp.start()].strip('.')
        if _match_prefix_to_keys(prefix, title_keys, year=year):
            return True, tot_int

    return False, 0


def info_from_name(release_title, title, year='', hdlr=None, episode_title=None, season=None, pack=None, airdate=None):
    """CocoScrapers source_utils.info_from_name() equivalent returning dotted `.metadata.tags.`."""
    try:
        rel = normalize(release_title).lower().replace('&', 'and').replace("'", '')
        rel = re.sub(r'[^a-z0-9]+', '.', rel)
        t = normalize(title).lower().replace('&', 'and').replace("'", '')
        t = re.sub(r'[^a-z0-9]+', '.', t)
        if airdate:
            ad = re.sub(r'[^0-9]+', '.', str(airdate))
            rel = rel.replace(ad, '')
        info = rel.replace(t, '')
        if year:
            info = info.replace(str(year), '')
        if hdlr:
            info = info.replace(str(hdlr).lower(), '')
        if episode_title:
            ep_t = normalize(episode_title).lower().replace('&', 'and').replace("'", '')
            ep_t = re.sub(r'[^a-z0-9]+', '.', ep_t)
            if ep_t:
                info = info.replace(ep_t, '')
        if pack == 'season' and season is not None:
            s_str = str(season)
            s_fill = s_str.zfill(2)
            for tok in (f'.s{s_str}', f'.s{s_fill}', f'.season.{s_str}', f'.season{s_str}', f'.season.{s_fill}', f'.season{s_fill}', 'complete'):
                info = info.replace(tok, '')
        elif pack == 'show':
            for tok in ('.all.seasons', 'seasons', 'season', 'the.complete', 'complete', 'all.torrent', 'total.series', 'tv.series', 'series', 'edited', 's1', 's01'):
                info = info.replace(tok, '')
        info = re.sub(r'\.+', '.', info).strip('.')
        return f'.{info}.' if info else '..'
    except Exception:
        return release_title_format(release_title)


def remove_undesirables(name_info):
    """Return True if dotted `name_info` contains an undesirable release tag (CAM/TS/sample/etc.)."""
    s = str(name_info or '').lower()
    if not s:
        return False
    if not s.startswith('.'):
        s = release_title_format(s)
    return any(tok in s for tok in UNDESIRABLES)


def remove_foreign_single_audio(name_info, raw_title='', lang_flags=''):
    """Return True if release indicates foreign single-audio / foreign dub (keeps English/Multi-English)."""
    s = str(name_info or '').lower()
    if s and not s.startswith('.'):
        s = release_title_format(s)

    # Always drop foreign dub/sub releases (e.g., MULTi.TRUEFRENCH, Dublado, VOSTFR, Dual-Lat)
    if s and any(tok in s for tok in _ALWAYS_DROP_DUBS_SUBS):
        return True

    # Check Torrentio flag line (e.g. 🇷🇺 / 🇪🇸 / 🇧🇷 without 🇬🇧 / 🇺🇸)
    flags = str(lang_flags or '')
    if flags:
        has_foreign_flag = any(fl in flags for fl in _FOREIGN_FLAG_EMOJIS)
        has_eng_flag = any(fl in flags for fl in _ENGLISH_FLAG_EMOJIS)
        if has_foreign_flag and not has_eng_flag:
            return True

    # Check Cyrillic / non-Latin foreign release titles (e.g. rutor/rutracker "Человек-паук / Spider-Man")
    if raw_title and _NON_LATIN_SCRIPT_RE.search(str(raw_title)):
        if not any(tok in s for tok in ('.eng.', '.english.')):
            return True

    if not s:
        return False
    if any(tok in s for tok in _ENGLISH_OR_MULTI_TOKENS):
        return False
    return any(tok in s for tok in _FOREIGN_LANG_TOKENS)


def get_release_quality(name_info, url=None):
    """Return `(quality, info_tags)` with accurate CAM/SCR/SD/720p/1080p/4K classification."""
    s = str(name_info or '').lower()
    if not s.startswith('.'):
        s = release_title_format(s)
    combined = f'{s}{release_title_format(url)}' if url else s

    # CAM / SCR take precedence over fake 1080p/720p tags on HDCAM/HDTS/DVDSCR releases
    if any(tok in combined for tok in ('.cam.', '.camrip.', '.hdcam.', '.hd.cam.', '.hqcam.', '.ts.', '.hdts.', '.hd.ts.', '.telesync.', '.tele.sync.', '.pdvd.', '.predvd.', '.tc.', '.hdtc.', '.telecine.', '.wp.', '.workprint.')):
        quality = 'CAM'
    elif any(tok in combined for tok in ('.scr.', '.screener.', '.dvdscr.', '.dvd.scr.', '.bdscr.')):
        quality = 'SCR'
    elif any(tok in combined for tok in ('.2160p.', '.4k.', '.uhd.')):
        quality = '4K'
    elif any(tok in combined for tok in ('.1080p.', '.1080i.', '.fhd.')):
        quality = '1080p'
    elif any(tok in combined for tok in ('.720p.', '.720i.')):
        quality = '720p'
    else:
        quality = 'SD'

    info = []
    if any(tok in s for tok in ('.remux.', '.bdremux.')):
        info.append('REMUX')
    elif any(tok in s for tok in ('.bluray.', '.blu-ray.', '.bdrip.', '.brrip.')):
        info.append('BLURAY')
    elif any(tok in s for tok in ('.web-dl.', '.webdl.', '.webrip.', '.web.')):
        info.append('WEB-DL')
    elif '.hdtv.' in s:
        info.append('HDTV')

    if any(tok in s for tok in ('.dv.', '.dovi.', '.dolby.vision.')):
        info.append('DV')
    if any(tok in s for tok in ('.hdr10plus.', '.hdr10+.', '.hdr10.', '.hdr.')):
        info.append('HDR')
    if any(tok in s for tok in ('.hevc.', '.x265.', '.h265.', '.h.265.')):
        info.append('HEVC')
    elif any(tok in s for tok in ('.av1.',)):
        info.append('AV1')
    elif any(tok in s for tok in ('.avc.', '.x264.', '.h264.', '.h.264.')):
        info.append('AVC')
    if any(tok in s for tok in ('.10bit.', '.10.bit.', '.hi10.', '.hi10p.')):
        info.append('10-BIT')
    if '.atmos.' in s:
        info.append('ATMOS')
    if any(tok in s for tok in ('.truehd.', '.true.hd.')):
        info.append('TRUEHD')
    elif any(tok in s for tok in ('.dts-hd.', '.dtshd.', '.dts.hd.', '.dts-x.', '.dtsx.')):
        info.append('DTS-HD')
    elif any(tok in s for tok in ('.ddp.', '.dd+.', '.eac3.', '.ddp5.1.', '.ddp2.0.')):
        info.append('DD+')
    elif any(tok in s for tok in ('.dd5.1.', '.ac3.', '.dd.5.1.')):
        info.append('DD')
    elif '.flac.' in s:
        info.append('FLAC')
    elif '.aac.' in s:
        info.append('AAC')
    if any(tok in s for tok in ('.dual.audio.', '.dualaudio.', '.multi.')):
        info.append('MULTI-AUDIO')
    return quality, info
