"""Read the publisher's timestamp from an already cited public article."""

from datetime import datetime
from html.parser import HTMLParser
from http.client import HTTPException
import re

from .public_http import fetch_public


class ArticleMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.timestamps = []
        self.linked_data = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "script":
            self.linked_data = attrs.get("type") == "application/ld+json"
        elif tag == "meta":
            field = attrs.get("property") or attrs.get("itemprop") or attrs.get("name")
            if field in {"article:published_time", "datePublished"} and attrs.get("content"):
                self.timestamps.insert(0, attrs["content"])

    def handle_endtag(self, tag):
        if tag == "script":
            self.linked_data = False

    def handle_data(self, data):
        if self.linked_data:
            self.timestamps.extend(re.findall(r'"datePublished"\s*:\s*"([^"]+)"', data))


def publisher_timestamp(url):
    try:
        _, mime, data = fetch_public(url, accept="text/html", limit=512 * 1024, redirects=0, truncate=True)
        if "html" not in mime.lower():
            return None
        metadata = ArticleMetadata()
        metadata.feed(data.decode("utf-8", errors="replace"))
        for value in metadata.timestamps:
            try:
                stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                continue
            if stamp.tzinfo is not None:
                return stamp.isoformat()
    except (OSError, HTTPException, ValueError):
        pass
    return None
