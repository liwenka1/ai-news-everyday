"""Dated leads for DeepCode's web research, using public publisher feeds."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import sys
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo


BEIJING = ZoneInfo("Asia/Shanghai")


def download(url):
    request = Request(url, headers={"User-Agent": "ai-news-everyday/1.0"})
    with urlopen(request, timeout=10) as response:
        return response.read()


def rss(name, url, day, *, pages=1):
    for page in range(1, pages + 1):
        feed = url if page == 1 else f"{url}?paged={page}"
        entries = ET.fromstring(download(feed)).findall("./channel/item")
        oldest = None
        for entry in entries:
            stamp = entry.findtext("pubDate")
            article_url = entry.findtext("link")
            if not stamp or not article_url:
                continue
            try:
                published = parsedate_to_datetime(stamp)
            except (TypeError, ValueError):
                continue
            if published.tzinfo is None:
                continue
            published = published.astimezone(BEIJING)
            oldest = min(oldest, published.date()) if oldest else published.date()
            if published.date() == day:
                yield {
                    "source": name, "title": entry.findtext("title"),
                    "url": article_url, "published": published.isoformat(),
                }
        if oldest is None or oldest < day:
            break


def releases(repo, day):
    data = json.loads(download(f"https://api.github.com/repos/{repo}/releases?per_page=50"))
    for release in data:
        if release["draft"] or release["prerelease"] or "nightly" in release["tag_name"].lower():
            continue
        stamp = release.get("published_at")
        if stamp and datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(BEIJING).date() == day:
            yield {
                "source": repo, "title": release["name"] or release["tag_name"],
                "url": release["html_url"], "published": stamp,
            }


def collect_leads(day):
    sources = {
        "OpenAI": rss("OpenAI", "https://openai.com/news/rss.xml", day),
        "Berkeley BAIR": rss("Berkeley BAIR", "https://bair.berkeley.edu/blog/feed.xml", day),
        "量子位": rss("量子位", "https://www.qbitai.com/feed", day, pages=5),
        "vLLM": releases("vllm-project/vllm", day),
        "Transformers": releases("huggingface/transformers", day),
    }

    def read_source(source):
        name, entries = source
        results = []
        try:
            results.extend(entries)
        except (OSError, HTTPException, ValueError, ET.ParseError, KeyError, TypeError) as error:
            print(f"{name} 订阅读取失败，将继续使用其他线索：{error}", file=sys.stderr)
        return results

    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        batches = list(pool.map(read_source, sources.items()))
    return list({item["url"]: item for batch in batches for item in batch}.values())
