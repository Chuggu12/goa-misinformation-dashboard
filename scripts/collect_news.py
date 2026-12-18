#!/usr/bin/env python3
"""Collect Goa misinformation headlines from public RSS and Atom feeds.

Each run reads the feeds listed in news_sources.json, keeps the items about
misinformation, scams or fact-checks in Goa, and appends the new ones to
data/news_auto.csv. A summary of the run goes to data/news_status.json.

Standard library only, so the scheduled job needs no pip install.
See scripts/README.md for how to run it and how to add a source.
"""

from __future__ import annotations

import argparse
import csv
import email.utils
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "news_sources.json"
DEFAULT_DATA_DIR = SCRIPT_DIR.parent / "data"
CSV_NAME = "news_auto.csv"
STATUS_NAME = "news_status.json"
PLACES_NAME = "places.json"

COLUMNS = [
    "found_at", "published", "source", "source_type", "title",
    "url", "theme", "place", "matched", "status",
]
SOURCE_TYPES = ("goa", "factcheck", "national")

# A generic client name: never put a person's name, email or repo link here.
USER_AGENT = "Mozilla/5.0 (compatible; news-collector/1.0)"
ROBOTS_AGENT = "news-collector"
FEED_ACCEPT = (
    "application/rss+xml, application/atom+xml, application/rdf+xml;q=0.9, "
    "application/xml;q=0.8, text/xml;q=0.8, */*;q=0.5"
)
ROBOTS_ACCEPT = "text/plain, */*;q=0.5"
# RFC 9309 asks crawlers to read at least 500 KiB of robots.txt.
ROBOTS_MAX_BYTES = 512 * 1024
RETRY_DELAY = 3

TRACKING_PARAMS = {"fbclid", "gclid", "ref", "ref_src", "cmpid", "mc_cid", "mc_eid"}
UTC = timezone.utc
# Indian outlets often omit the zone; their clocks run on India time.
IST = timezone(timedelta(hours=5, minutes=30))

MAX_TITLE = 300
MAX_MATCHED = 5
DEFAULT_TIMEOUT = 30
DEFAULT_INTERVAL = 30
DEFAULT_LIMITS = {"max_age_days": 21, "max_rows": 2000, "max_bytes": 5_000_000}

TAG_RE = re.compile(r"<!--.*?-->|</?[A-Za-z][^<>]*>", re.S)
RDF_ABOUT = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about"


class ConfigError(Exception):
    """The config file is missing, unreadable or invalid."""


class DataFileError(Exception):
    """An input or output data file can't be read or written."""


class SourceError(Exception):
    """One source failed; the run carries on with the others."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- config


def load_config(path: Path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except OSError as e:
        raise ConfigError(f"cannot read {path}: {e.strerror or e}") from e
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} is not valid JSON: {e}") from e
    validate_config(cfg)
    return cfg


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_keywords(value, where: str) -> None:
    if not isinstance(value, list):
        raise ConfigError(f'"{where}" must be a list of words')
    for kw in value:
        if not isinstance(kw, str) or not kw.strip().rstrip("*").strip():
            raise ConfigError(f'"{where}" has an empty or non-text entry: {kw!r}')


def validate_config(cfg) -> None:
    if not isinstance(cfg, dict):
        raise ConfigError("the config must be a JSON object")

    sources = cfg.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ConfigError('"sources" must be a non-empty list')
    seen = set()
    for i, src in enumerate(sources):
        where = f"sources[{i}]"
        if not isinstance(src, dict):
            raise ConfigError(f"{where} must be an object")
        for key in ("id", "name", "url", "type"):
            if not isinstance(src.get(key), str) or not src[key].strip():
                raise ConfigError(f'{where}: "{key}" must be a non-empty text')
        # The id names the offline fixture file, so keep it filename-safe.
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", src["id"]):
            raise ConfigError(f'{where}: "id" may use only a-z, 0-9 and "-"')
        if src["id"] in seen:
            raise ConfigError(f'{where}: id "{src["id"]}" is used twice')
        seen.add(src["id"])
        if src["type"] not in SOURCE_TYPES:
            raise ConfigError(f'{where}: "type" must be one of {", ".join(SOURCE_TYPES)}')
        if not re.match(r"https?://[^/\s]+", src["url"], re.I):
            raise ConfigError(f'{where}: "url" must start with https:// or http://')
        timeout = src.get("timeout", DEFAULT_TIMEOUT)
        if not _is_number(timeout) or timeout <= 0:
            raise ConfigError(f'{where}: "timeout" must be a positive number of seconds')

    for key in ("misinformation_keywords", "goa_words", "exclusion_keywords"):
        _check_keywords(cfg.get(key), key)

    aliases = cfg.get("place_aliases", {})
    if not isinstance(aliases, dict) or not all(
        isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        for k, v in aliases.items()
    ):
        raise ConfigError('"place_aliases" must map a spelling to a place name')

    rules = cfg.get("theme_rules", [])
    if not isinstance(rules, list):
        raise ConfigError('"theme_rules" must be a list')
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict) or not isinstance(rule.get("theme"), str) \
                or not re.fullmatch(r"[a-z0-9-]+", rule["theme"]):
            raise ConfigError(f'theme_rules[{i}] needs a "theme" id such as "scams-fraud"')
        _check_keywords(rule.get("keywords"), f"theme_rules[{i}].keywords")

    limits = cfg.get("limits", {})
    if not isinstance(limits, dict):
        raise ConfigError('"limits" must be an object')
    for key in DEFAULT_LIMITS:
        value = limits.get(key, DEFAULT_LIMITS[key])
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ConfigError(f'limits.{key} must be a positive whole number')

    interval = cfg.get("interval_minutes", DEFAULT_INTERVAL)
    if not isinstance(interval, int) or isinstance(interval, bool) or interval <= 0:
        raise ConfigError('"interval_minutes" must be a positive whole number')


def get_limits(cfg: dict) -> dict:
    limits = dict(DEFAULT_LIMITS)
    limits.update(cfg.get("limits", {}))
    return limits


# ---------------------------------------------------------------- places


def find_places_file(data_dir: Path) -> Path | None:
    # Fall back to the repo copy so a scratch --data-dir still knows the places.
    for path in (data_dir / PLACES_NAME, DEFAULT_DATA_DIR / PLACES_NAME):
        if path.is_file():
            return path
    return None


def load_places(path: Path | None) -> list[tuple[str, list[str]]]:
    """Return (name, aliases) for every place in places.json."""
    if path is None:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise DataFileError(f"cannot read {path}: {e}") from e
    places = data.get("places") if isinstance(data, dict) else None
    if not isinstance(places, dict):
        raise DataFileError(f'{path} has no "places" object')
    out = []
    for place in places.values():
        if not isinstance(place, dict):
            continue
        name = place.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        aliases = place.get("aliases") or []
        if not isinstance(aliases, list):
            aliases = []
        out.append((name.strip(), [a.strip() for a in aliases if isinstance(a, str) and a.strip()]))
    return out


# ---------------------------------------------------------------- matching


def keyword_regex(keyword: str, literal: bool = False) -> re.Pattern:
    """Whole-word, case-insensitive pattern for one config entry.

    A trailing * makes it a prefix (unless literal, as for place names); the
    words of a phrase may be split by any whitespace or by a hyphen, so
    "fact check" also finds "fact-check".
    """
    kw = keyword.strip()
    prefix = not literal and kw.endswith("*")
    if prefix:
        kw = kw[:-1].rstrip()
    body = r"(?:\s+|\s*-\s*)".join(re.escape(word) for word in kw.split())
    if prefix:
        body += r"\w*"
    # Lookarounds act as \b here and stay correct if an entry ends in a symbol.
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.I)


def compile_keywords(keywords, literal: bool = False, seen: set | None = None) -> list[tuple[str, re.Pattern]]:
    """(label, pattern) pairs, skipping repeats (case-insensitive)."""
    out = []
    seen = set() if seen is None else seen
    for kw in keywords:
        label = " ".join(kw.split())
        if label.lower() in seen:
            continue
        seen.add(label.lower())
        out.append((label, keyword_regex(label, literal)))
    return out


def matched_labels(compiled, text: str) -> list[str]:
    return [label for label, rx in compiled if rx.search(text)]


class Rules:
    """Keyword lists, theme rules and place spellings, compiled once per run."""

    def __init__(self, cfg: dict, places: list[tuple[str, list[str]]]):
        self.warnings: list[str] = []
        self.misinfo = compile_keywords(cfg["misinformation_keywords"])
        self.exclusion = compile_keywords(cfg["exclusion_keywords"])
        self.themes = [
            (rule["theme"], compile_keywords(rule["keywords"]))
            for rule in cfg.get("theme_rules", [])
        ]

        spellings: dict[str, list[str]] = {}
        names = {}
        for name, aliases in places:
            names.setdefault(name.lower(), name)
            spellings.setdefault(names[name.lower()], []).extend([name] + aliases)
        for alias, target in cfg.get("place_aliases", {}).items():
            real = names.get(target.strip().lower())
            if real is None:
                self.warnings.append(
                    f'place alias "{alias}" points to "{target}", which is not in places.json; ignored'
                )
                continue
            spellings[real].append(alias)
        self.places = [
            (name, compile_keywords(words, literal=True))
            for name, words in spellings.items()
        ]
        # goa_words first, so "Goa" is the label a fact-check row shows when present.
        seen: set = set()
        self.goa = compile_keywords(cfg["goa_words"], seen=seen)
        for words in spellings.values():
            self.goa += compile_keywords(words, literal=True, seen=seen)

    def assess(self, title: str, description: str, source_type: str) -> dict | None:
        """Return theme and matched keywords if the item is kept, else None."""
        text = f"{title}\n{description}"
        # Exclusions protect victims' privacy, so they beat every keep rule.
        if any(rx.search(text) for _, rx in self.exclusion):
            return None
        mis = matched_labels(self.misinfo, text)
        goa = [] if source_type == "goa" else matched_labels(self.goa, text)[:1]
        if source_type == "goa":
            keep = bool(mis)
        elif source_type == "factcheck":
            keep = bool(goa)
        else:
            keep = bool(mis) and bool(goa)
        if not keep:
            return None
        matched = mis[: MAX_MATCHED - len(goa)] + goa
        return {"theme": self.theme(text), "matched": "; ".join(matched)}

    def theme(self, text: str) -> str:
        for theme, compiled in self.themes:
            if any(rx.search(text) for _, rx in compiled):
                return theme
        return "other"

    def place(self, title: str) -> str:
        found = [name for name, compiled in self.places if any(rx.search(title) for _, rx in compiled)]
        return found[0] if len(found) == 1 else ""


# ---------------------------------------------------------------- cleaning


def clean_text(raw: str, tag_gap: str = " ") -> str:
    s = TAG_RE.sub(tag_gap, raw or "")
    s = html.unescape(s)
    # Some feeds escape their HTML twice, so tags can appear only now.
    s = TAG_RE.sub(tag_gap, s)
    return " ".join(s.split())


def shorten(text: str, limit: int = MAX_TITLE) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if not text[limit - 1].isspace():
        space = cut.rfind(" ")
        if space > 0:
            cut = cut[:space]
    return cut.rstrip(" ,;:-–—") + "…"


def clean_title(raw: str) -> str:
    # Inline tags such as <b> sit inside a sentence, so drop them without a gap.
    title = clean_text(raw, tag_gap="")
    # A leading = + - @ would run as a formula when the sheet opens in Excel.
    title = title.lstrip("=+-@ \t")
    return shorten(title)


def _is_tracking(param: str) -> bool:
    key = urllib.parse.unquote_plus(param.split("=", 1)[0]).strip().lower()
    return key.startswith("utm_") or key in TRACKING_PARAMS


def _kept_params(query: str) -> list[str]:
    return [p for p in query.split("&") if p and not _is_tracking(p)]


def clean_url(link: str) -> str:
    """The item link without tracking parameters, or '' if it isn't http(s)."""
    link = (link or "").strip().replace(" ", "%20")
    if not re.match(r"https?://", link, re.I) or any(ord(c) < 33 for c in link):
        return ""
    try:
        parts = urllib.parse.urlsplit(link)
        if not parts.hostname:
            return ""
    except ValueError:
        return ""
    query = "&".join(_kept_params(parts.query))
    return urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc, parts.path, query, parts.fragment))


def url_key(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit((url or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    if not host:
        return ""
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/")
    if path.lower().endswith("/amp"):
        path = path[:-4].rstrip("/")
    query = sorted(_kept_params(parts.query))
    return host + path + ("?" + "&".join(query) if query else "")


def title_key(title: str) -> str:
    key = "".join(ch for ch in (title or "").lower() if ch.isalnum())
    # Short titles ("Fact check") repeat by chance, so only long ones count.
    return key if len(key) >= 20 else ""


def parse_date(text: str) -> datetime | None:
    text = (text or "").strip()
    if not text:
        return None
    dt = None
    try:
        dt = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError, OverflowError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    try:
        return dt.astimezone(UTC)
    except (OverflowError, ValueError):
        return None


def fmt_time(dt: datetime | None) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else ""


# ---------------------------------------------------------------- feeds


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def parse_feed(body: bytes) -> list[dict]:
    """Parse RSS 2.0, RSS 1.0 (RDF) or Atom into a list of raw items."""
    # Refuse entity declarations before expat sees them (billion-laughs style tricks).
    if b"<!entity" in body.lower():
        raise SourceError("refused: the feed declares an XML entity (<!ENTITY)")
    # UTF-16 would hide <!ENTITY from the check above.
    if b"\x00" in body[:512]:
        raise SourceError("refused: UTF-16 feeds are not supported")
    body = body.lstrip()
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:].lstrip()
    try:
        root = ET.fromstring(body)
    except ET.ParseError as e:
        raise SourceError(f"not valid XML: {e}") from e
    if _local(root.tag) not in ("rss", "RDF", "feed"):
        raise SourceError(f"not an RSS or Atom feed (root element <{_local(root.tag)}>)")
    return [_parse_entry(el) for el in root.iter() if _local(el.tag) in ("item", "entry")]


def _parse_entry(el) -> dict:
    title = description = content = link = guid = ""
    dates: dict[str, str] = {}
    for child in el:
        name = _local(child.tag)
        if name == "title" and not title:
            title = _text(child)
        elif name in ("description", "summary") and not description:
            description = _text(child)
        elif name == "content" and not content:
            content = _text(child)
        elif name == "link" and not link:
            href = child.get("href")
            if href is not None:
                # Atom: the alternate link is the article; self/edit/enclosure are not.
                if child.get("rel", "alternate") == "alternate":
                    link = href.strip()
            else:
                link = _text(child)
        elif name == "guid" and not guid:
            if child.get("isPermaLink", "true").lower() != "false":
                guid = _text(child)
        elif name in ("pubDate", "published", "date", "updated") and name not in dates:
            dates[name] = _text(child)
    if not link:
        link = guid or el.get(RDF_ABOUT, "")
    published = None
    for name in ("pubDate", "published", "date", "updated"):
        published = parse_date(dates.get(name, ""))
        if published:
            break
    return {
        "title": title,
        "description": description or content,
        "link": link,
        "published": published,
    }


# ---------------------------------------------------------------- network


def _describe(exc: BaseException) -> str:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
        return "timed out"
    return f"connection error: {reason}"[:200]


def http_get(url: str, timeout: float, max_bytes: int, accept: str, truncate: bool = False) -> bytes:
    """GET with one retry after 3 s on a timeout, connection error or 5xx."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                length = resp.headers.get("Content-Length", "")
                if not truncate and length.isdigit() and int(length) > max_bytes:
                    raise SourceError(f"feed is larger than {max_bytes} bytes")
                body = resp.read(max_bytes + 1)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code >= 500 and attempt == 1:
                time.sleep(RETRY_DELAY)
                continue
            raise SourceError(f"HTTP {e.code}", status=e.code) from None
        except (OSError, ValueError) as e:
            # URLError, timeouts, resets and TLS errors are all OSError.
            if attempt == 1:
                time.sleep(RETRY_DELAY)
                continue
            raise SourceError(_describe(e)) from None
        if len(body) > max_bytes:
            if truncate:
                return body[:max_bytes]
            raise SourceError(f"feed is larger than {max_bytes} bytes")
        return body
    raise SourceError("no response")  # not reached; keeps type checkers calm


def load_robots(robots_url: str, timeout: float):
    """A parser for robots.txt, or None when it is unreachable (RFC 9309)."""
    parser = urllib.robotparser.RobotFileParser(robots_url)
    try:
        body = http_get(robots_url, timeout, ROBOTS_MAX_BYTES, ROBOTS_ACCEPT, truncate=True)
    except SourceError as e:
        if e.status is not None and 400 <= e.status < 500:
            lines = []  # no robots.txt (404 and friends): everything is allowed
        else:
            return None
    else:
        lines = body.decode("utf-8", "replace").splitlines()
    parser.parse(lines)
    # parse() alone leaves can_fetch() answering False until this is set.
    parser.modified()
    return parser


def robots_verdict(url: str, timeout: float, cache: dict) -> str:
    """'' when the URL may be fetched, otherwise the reason to skip it."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in cache:
        cache[base] = load_robots(base + "/robots.txt", timeout)
    parser = cache[base]
    if parser is None:
        return "robots.txt unreachable"
    if not parser.can_fetch(ROBOTS_AGENT, url):
        return "blocked by robots.txt"
    return ""


def fetch_live(src: dict, max_bytes: int, robots_cache: dict) -> bytes:
    timeout = src.get("timeout", DEFAULT_TIMEOUT)
    verdict = robots_verdict(src["url"], timeout, robots_cache)
    if verdict:
        raise SourceError(verdict)
    return http_get(src["url"], timeout, max_bytes, FEED_ACCEPT)


def read_offline(src: dict, folder: Path, max_bytes: int) -> bytes:
    path = folder / f"{src['id']}.xml"
    if not path.is_file():
        raise SourceError(f"offline file not found: {path.name}")
    try:
        if path.stat().st_size > max_bytes:
            raise SourceError(f"feed is larger than {max_bytes} bytes")
        return path.read_bytes()
    except OSError as e:
        raise SourceError(f"cannot read {path.name}: {e.strerror or e}") from None


# ---------------------------------------------------------------- the sheet


def read_sheet(path: Path):
    """Return (extra column names, rows, file bytes or None, how it was saved).

    The last item is "" for UTF-8, else "UTF-16" or "Windows code page": the run then saves the
    sheet as UTF-8 again. Each row is a dict of the standard columns plus "_extra": the values of
    the user's own columns, in their original order.
    """
    if not path.exists():
        return [], [], None, ""
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise DataFileError(f"cannot read {path}: {e.strerror or e}") from e
    legacy = ""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        # Windows PowerShell 5.1's Out-File and > write UTF-16 with this marker.
        try:
            text = raw[2:].decode("utf-16-le" if raw[:2] == b"\xff\xfe" else "utf-16-be")
        except UnicodeDecodeError as e:
            raise DataFileError(f'{path} is UTF-16 with a damaged character; '
                                'save it as "CSV UTF-8"') from e
        if "\x00" in text:  # saved again as UTF-8, the next run would refuse its own file
            raise DataFileError(f'{path} holds NUL characters; save it as "CSV UTF-8"')
        legacy = "UTF-16"
    elif b"\x00" in raw:
        # Excel's CSV saves never hold a NUL byte; UTF-16 without its marker does.
        raise DataFileError(f'{path} holds NUL bytes, so it is not a CSV file Excel saved; '
                            'save it as "CSV UTF-8"')
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            if raw.startswith(b"\xef\xbb\xbf"):
                # The marker Excel's "CSV UTF-8" adds makes Excel read the file as UTF-8 again.
                raise DataFileError(f'{path} has bytes that are not UTF-8; open it in Excel and '
                                    'save it as "CSV UTF-8" again') from e
            # Excel's plain "CSV (Comma delimited)" saves in the Windows code page. Read that too,
            # so one such save doesn't stop the job; the run then saves the sheet as UTF-8 again.
            # But a UTF-8 sheet with a damaged byte, read as Windows-1252, would have every accent
            # garbled. Read as UTF-8, Windows-1252 text is mostly bad bytes and a damaged UTF-8
            # sheet mostly good characters, so count them; a tie is refused.
            loose = raw.decode("utf-8", errors="replace")
            bad = loose.count("\N{REPLACEMENT CHARACTER}")
            good = sum(1 for ch in loose if ord(ch) > 0x7F
                       and ch not in "\N{REPLACEMENT CHARACTER}\N{ZERO WIDTH NO-BREAK SPACE}")
            text = None
            if bad > good:
                try:
                    text = raw.decode("cp1252")
                except UnicodeDecodeError:
                    pass
            if text is None:
                # Without the marker, Excel opens it in the Windows code page. That is right for
                # the owner's own plain "CSV" save (a rare tie lands here) but garbles a damaged
                # UTF-8 sheet, so give both ways and let the owner pick by what they last did.
                raise DataFileError(
                    f'{path} is not UTF-8. If you last saved it from Excel as plain "CSV", open '
                    'it in Excel and save it as "CSV UTF-8". Otherwise restore the last good '
                    f"copy (on github.com: data/{path.name} > History), or open it through "
                    "Excel's Data > From Text/CSV with File origin \"65001: Unicode (UTF-8)\" and "
                    '"Do not detect data types" (so the times stay as they are), then save it as '
                    '"CSV UTF-8"') from e
            legacy = "Windows code page"
    try:
        table = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as e:
        raise DataFileError(f"cannot read {path}: {e}") from e
    # Empty rows above the column names are skipped, as the page does.
    while table and not any(cell.strip() for cell in table[0]):
        table.pop(0)
    # Tab- or semicolon-separated saves, or a sheet that lost its names row, would be read as
    # unknown columns and rewritten without the user's rows, so stop and leave the file alone.
    if table and not {"title", "url"} <= {name.strip() for name in table[0]}:
        raise DataFileError(f'{path}: the first row must be the column names (title, url, ...); '
                            'save it as "CSV UTF-8"')
    if not table:
        return [], [], raw, legacy

    header = table[0]
    standard = {}
    extra_index = []
    for i, name in enumerate(header):
        clean = name.strip()
        if clean in COLUMNS and clean not in standard:
            standard[clean] = i
        else:
            extra_index.append(i)
    extras = [header[i] for i in extra_index]

    rows = []
    for cells in table[1:]:
        if not any(cell.strip() for cell in cells):
            continue

        def cell(i):
            return cells[i] if i < len(cells) else ""

        row = {col: cell(standard[col]) if col in standard else "" for col in COLUMNS}
        row["_extra"] = [cell(i) for i in extra_index]
        rows.append(row)
    return extras, rows, raw, legacy


def render_sheet(extras: list[str], rows: list[dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(COLUMNS + extras)
    for row in rows:
        extra = list(row.get("_extra", []))
        extra += [""] * (len(extras) - len(extra))
        writer.writerow([row.get(col, "") for col in COLUMNS] + extra)
    # utf-8-sig, like the main dataset, so Excel reads the accents right.
    return ("﻿" + buf.getvalue()).encode("utf-8")


def sort_rows(rows: list[dict]) -> list[dict]:
    rows = sorted(rows, key=lambda r: r.get("url", ""))
    return sorted(rows, key=lambda r: (r.get("found_at", ""), r.get("published", "")), reverse=True)


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise DataFileError(f"cannot write {path}: {e.strerror or e}") from e


# ---------------------------------------------------------------- the run


def collect_source(src, entries, rules, limits, now, seen_urls, seen_titles):
    """Turn one feed's items into new rows; returns (matched count, rows, keys)."""
    cutoff = now - timedelta(days=limits["max_age_days"])
    found_at = fmt_time(now)
    matched = 0
    rows = []
    new_urls, new_titles = set(), set()
    for entry in entries:
        title = clean_title(entry["title"])
        url = clean_url(entry["link"])
        if not title or not url:
            continue
        published = entry["published"]
        if published and published < cutoff:
            continue
        verdict = rules.assess(title, clean_text(entry["description"]), src["type"])
        if verdict is None:
            continue
        matched += 1
        ukey, tkey = url_key(url), title_key(title)
        if ukey in seen_urls or ukey in new_urls or (tkey and (tkey in seen_titles or tkey in new_titles)):
            continue
        new_urls.add(ukey)
        if tkey:
            new_titles.add(tkey)
        rows.append({
            "found_at": found_at,
            "published": fmt_time(published),
            "source": src["name"],
            "source_type": src["type"],
            "title": title,
            "url": url,
            "theme": verdict["theme"],
            "place": rules.place(title),
            "matched": verdict["matched"],
            "status": "new",
            "_extra": [],
        })
    return matched, rows, new_urls, new_titles


def run(config_path: Path, data_dir: Path, offline_dir: Path | None, now: datetime) -> int:
    try:
        cfg = load_config(config_path)
    except ConfigError as e:
        print(f"config error: {e}", file=sys.stderr)
        return 1
    limits = get_limits(cfg)
    csv_path = data_dir / CSV_NAME
    status_path = data_dir / STATUS_NAME

    try:
        places_file = find_places_file(data_dir)
        rules = Rules(cfg, load_places(places_file))
        extras, rows, old_bytes, legacy = read_sheet(csv_path)
    except DataFileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if legacy == "UTF-16":
        print(f"warning: {CSV_NAME} was saved as UTF-16 (for example by Windows PowerShell); "
              "saving it as UTF-8 again", file=sys.stderr)
    elif legacy:
        print(f'warning: {CSV_NAME} was saved as plain "CSV" (Windows code page); '
              'saving it as UTF-8 again', file=sys.stderr)
    if places_file is None:
        print(f"warning: {PLACES_NAME} not found; place names are not matched", file=sys.stderr)
    for warning in rules.warnings:
        print(f"warning: {warning}", file=sys.stderr)

    seen_urls = {url_key(r["url"]) for r in rows} - {""}
    seen_titles = {title_key(r["title"]) for r in rows} - {""}
    robots_cache: dict = {}
    stats, new_rows = [], []
    width = max(len(src["id"]) for src in cfg["sources"])

    for src in cfg["sources"]:
        stat = {"id": src["id"], "name": src["name"], "type": src["type"],
                "ok": False, "items": 0, "matched": 0, "added": 0, "error": ""}
        try:
            if offline_dir is not None:
                body = read_offline(src, offline_dir, limits["max_bytes"])
            else:
                body = fetch_live(src, limits["max_bytes"], robots_cache)
            entries = parse_feed(body)
            matched, added, urls, titles = collect_source(
                src, entries, rules, limits, now, seen_urls, seen_titles)
        except SourceError as e:
            stat["error"] = str(e)
        except Exception as e:  # one bad source must never stop the run
            stat["error"] = f"unexpected error: {type(e).__name__}: {e}"[:200]
        else:
            stat.update(ok=True, items=len(entries), matched=matched, added=len(added))
            new_rows.extend(added)
            seen_urls |= urls
            seen_titles |= titles
        stats.append(stat)
        if stat["ok"]:
            print(f"{src['id']:<{width}}  ok      {stat['items']} items, "
                  f"{stat['matched']} matched, {stat['added']} added")
        else:
            print(f"{src['id']:<{width}}  FAILED  {stat['error']}")

    all_rows = sort_rows(rows + new_rows)[: limits["max_rows"]]
    try:
        empty_file = old_bytes is None or not old_bytes.strip(b"\xef\xbb\xbf \t\r\n")
        # A run with nothing new leaves the sheet alone, so git sees no change.
        if new_rows or empty_file or legacy or len(rows) > limits["max_rows"]:
            data = render_sheet(extras, all_rows)
            if data != old_bytes:
                write_atomic(csv_path, data)
        else:
            all_rows = rows

        status = {
            "checked_at": fmt_time(now),
            "interval_minutes": cfg.get("interval_minutes", DEFAULT_INTERVAL),
            "sources_total": len(stats),
            "sources_ok": sum(1 for s in stats if s["ok"]),
            "added": len(new_rows),
            "rows": len(all_rows),
            "sources": stats,
        }
        text = json.dumps(status, indent=2, ensure_ascii=False) + "\n"
        write_atomic(status_path, text.encode("utf-8"))
    except DataFileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"Total: {status['sources_ok']}/{status['sources_total']} sources ok, "
          f"{status['added']} added, {status['rows']} rows")
    return 0


def parse_now(text: str) -> datetime:
    try:
        dt = datetime.fromisoformat(text.strip())
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO date and time: {text!r}") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).replace(microsecond=0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect Goa misinformation headlines from news feeds.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="sources and keyword config (default: scripts/news_sources.json)")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                        help="folder for news_auto.csv and news_status.json (default: data)")
    parser.add_argument("--offline", type=Path, metavar="FIXTURE_DIR",
                        help="read each source from FIXTURE_DIR/<source id>.xml, no network")
    parser.add_argument("--now", type=parse_now,
                        help="run time in UTC, e.g. 2026-12-18T05:00:00Z (default: now)")
    args = parser.parse_args(argv)
    now = args.now or datetime.now(UTC).replace(microsecond=0)
    return run(args.config, args.data_dir, args.offline, now)


if __name__ == "__main__":
    # Windows consoles default to a legacy code page; headlines need UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
