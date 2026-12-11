"""Bounded HTTPS reads from public publishers, including their media CDNs."""

from contextlib import closing
from http.client import HTTPSConnection
from ipaddress import ip_address
import socket
import ssl
from urllib.parse import urljoin, urlsplit, urlunsplit


def fetch_public(url, *, accept, limit, redirects=3, truncate=False):
    for attempt in range(redirects + 1):
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme != "https" or not host or parts.username is not None or
                parts.port not in (None, 443) or any(ord(c) < 33 or c in "<>\\" for c in url)):
            raise ValueError("不是公开 HTTPS 地址")
        rows = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses = [ip_address(row[4][0]) for row in rows]
        public = sorted((ip for ip in addresses if ip.is_global and not ip.is_multicast), key=lambda ip: ip.version)
        if not public:
            raise ValueError("地址没有公开网络端点")
        path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        with closing(HTTPSConnection(host, timeout=8)) as conn:
            with socket.create_connection((str(public[0]), 443), timeout=8) as sock:
                conn.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
                conn.request("GET", path, headers={"User-Agent": "ai-news-everyday/1.0", "Accept": accept,
                                                   "Accept-Encoding": "identity"})
                with conn.getresponse() as response:
                    location = response.getheader("Location")
                    if response.status in (301, 302, 303, 307, 308) and location and attempt < redirects:
                        url = urljoin(url, location)
                        continue
                    if response.status != 200:
                        raise ValueError(f"来源服务器返回 HTTP {response.status}")
                    data = response.read(limit if truncate else limit + 1)
                    if len(data) > limit:
                        raise ValueError("来源文件超过下载上限")
                    return url, response.getheader("Content-Type", ""), data
