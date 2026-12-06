"""Read the publisher's timestamp from an already cited public article."""

from contextlib import closing
from datetime import datetime
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address
import re
import socket
import ssl
from urllib.parse import urlsplit, urlunsplit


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
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "https" or not host or parts.username is not None or parts.port not in (None, 443):
            return None
        # The URL came from web research. Connect to a checked public address and
        # verify TLS for the original hostname. Redirects are left to DeepCode.
        resolved = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = (ip_address(row[4][0]) for row in resolved)
        address = next((ip for ip in addresses if ip.is_global and not ip.is_multicast), None)
        if not address:
            return None
        path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        with closing(HTTPSConnection(host, timeout=6)) as conn:
            with socket.create_connection((str(address), 443), timeout=6) as sock:
                conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
                conn.request("GET", path, headers={"User-Agent": "ai-news-everyday/1.0", "Accept": "text/html"})
                with conn.getresponse() as response:
                    if response.status != 200 or "html" not in response.getheader("Content-Type", ""):
                        return None
                    page = response.read(512 * 1024).decode("utf-8", errors="replace")
        metadata = ArticleMetadata()
        metadata.feed(page)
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
