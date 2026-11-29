"""Read public RSS 2.0 and Atom feeds for scheduled updates."""

import hashlib
from html import unescape
import re
from time import monotonic
from unicodedata import normalize
from urllib.parse import quote, urljoin, urlsplit
from xml.etree import ElementTree

import requests

from agent.tools.utils.url_safety import host_allowed, safe_get, strict_url_guard, validate_url_safe

_ATOM = "{http://www.w3.org/2005/Atom}"
_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"
_MAX_BYTES = 1024 * 1024
MAX_ENTRIES = 500
FEED_FILTER_FIELDS = ("include_keywords", "exclude_keywords")


def _search_text(value):
    return normalize("NFKC", value).casefold()


def normalize_feed_filters(options):
    filters = {}
    for key in FEED_FILTER_FIELDS:
        if key not in options:
            continue
        words = options[key]
        if not isinstance(words, list) or len(words) > 30:
            raise ValueError(f"{key} must be a list with at most 30 keywords.")
        unique = {}
        for word in words:
            if not isinstance(word, str) or len(word.strip()) > 100:
                raise ValueError(f"{key} requires text keywords of at most 100 characters.")
            word = word.strip()
            if word:
                unique.setdefault(_search_text(word), word)
        filters[key] = list(unique.values())
    return filters


def matches_feed_filters(entry, action):
    include = action.get("include_keywords", [])
    exclude = action.get("exclude_keywords", [])
    if not include and not exclude:
        return True
    text = _search_text("\n".join((entry.get("title", ""), entry.get("summary", ""))))
    excluded_text = text + "\n" + _search_text(entry.get("url", ""))
    return (not include or any(_search_text(word) in text for word in include)) and not any(
        _search_text(word) in excluded_text for word in exclude
    )


def normalize_feed_url(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a public HTTP or HTTPS feed URL.")
    value = value.strip()
    if len(value) > 2048 or any(c.isspace() or ord(c) < 32 or c == "\\" for c in value):
        raise ValueError("Invalid feed URL.")
    url = urlsplit(value)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or url.password is not None or url.fragment):
        raise ValueError("Expected a public HTTP or HTTPS feed URL without credentials or a fragment.")
    if url.port == 0:
        raise ValueError("Invalid feed port.")
    return value


class _FeedTreeBuilder(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("Feed XML declarations with a DTD are unsupported.")


def _text(node, path):
    child = node.find(path)
    return " ".join("".join(child.itertext()).split()) if child is not None else ""


def _article_url(base, href):
    if not href:
        return ""
    try:
        url = normalize_feed_url(urljoin(base, href))
    except ValueError:
        return ""
    return quote(url, safe=":/?&=+#;@!$*+,~%[]'-_")


def parse_feed(data: bytes, source: str) -> list:
    try:
        root = ElementTree.fromstring(data, parser=ElementTree.XMLParser(target=_FeedTreeBuilder()))
    except ElementTree.ParseError as exc:
        raise ValueError("Invalid feed XML.") from exc
    source = urljoin(source, root.get(_XML_BASE, ""))
    if root.tag == _ATOM + "feed":
        nodes = root.iterfind(_ATOM + "entry")
        prefix = _ATOM
    elif root.tag == "rss" and root.find("channel") is not None:
        channel = root.find("channel")
        source = urljoin(source, channel.get(_XML_BASE, ""))
        nodes = channel.iterfind("item")
        prefix = ""
    else:
        raise ValueError("Expected an RSS 2.0 or Atom feed.")

    entries = {}
    for node in nodes:
        title = _text(node, prefix + "title")
        base = urljoin(source, node.get(_XML_BASE, ""))
        if prefix:
            link = next((link for link in node.iterfind(_ATOM + "link")
                         if link.get("rel", "alternate") == "alternate"), None)
            href = link.get("href", "") if link is not None else ""
            if link is not None:
                base = urljoin(base, link.get(_XML_BASE, ""))
            identity = _text(node, _ATOM + "id")
            summary = _text(node, _ATOM + "summary") or _text(node, _ATOM + "content")
        else:
            href = _text(node, "link")
            identity = _text(node, "guid")
            summary = _text(node, "description")
        link_url = _article_url(base, href)
        identity = identity or link_url or title
        if identity:
            entry_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            entries.setdefault(entry_id, {
                "id": entry_id,
                "title": title[:250],
                "url": link_url,
                "summary": unescape(re.sub(r"<[^>]*>", " ", summary[:4000])),
            })
        if len(entries) == MAX_ENTRIES:
            break
    return list(entries.values())


def fetch_feed(url: str) -> list:
    from config import conf

    url = normalize_feed_url(url)
    # A transparent proxy can supply synthetic DNS addresses for public hosts.
    # Trust names only when the instance operator specifically listed them.
    configured = conf().get("scheduler_trusted_feed_domains", [])
    trusted = tuple(domain.strip().lower() for domain in configured
                    if isinstance(domain, str) and domain.strip()) if isinstance(configured, list) else ()
    host = urlsplit(url).hostname
    domains = tuple(domain for domain in trusted if host_allowed(host, (domain,)))
    deadline = monotonic() + 20
    try:
        with strict_url_guard(domains):
            validate_url_safe(url)
            with safe_get(url, timeout=8, max_redirects=3, stream=True,
                          auth=lambda request: request) as response:
                if response.status_code != 200:
                    raise ValueError(f"Feed check failed (HTTP {response.status_code}).")
                data = bytearray()
                for chunk in response.iter_content(chunk_size=16384):
                    data.extend(chunk)
                    if len(data) > _MAX_BYTES or monotonic() > deadline:
                        raise ValueError("Feed exceeded the size or download time limit.")
                return parse_feed(bytes(data), response.url)
    except requests.RequestException as exc:
        raise ValueError("Could not fetch the feed.") from exc
