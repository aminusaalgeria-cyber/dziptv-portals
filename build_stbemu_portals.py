#!/usr/bin/env python3
"""
Public content indexer for:
  - https://stbemuiptvcodes.com/ (WordPress REST API)
  - https://stbstalker.alaaeldinee.com/ (Blogger JSON feed)

It indexes public post/page metadata, cleaned text, publication dates, and
article links into site_content.json.

It deliberately does not extract, pair, validate, or export MAC addresses,
portal login endpoints, or access credentials.
"""

import json
import re
import html
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse


UA = {
    "User-Agent": "Mozilla/5.0 (compatible; PublicContentIndexer/1.0)"
}
TIMEOUT = 30
RETRIES = 3
DELAY = 0.25
MAX_RESULTS = 100

WP_BASE = "https://stbemuiptvcodes.com/wp-json/wp/v2"
BLOGGER_FEED = (
    "https://stbstalker.alaaeldinee.com/feeds/posts/default"
    "?alt=json&max-results=150&start-index={}"
)

OUTPUT_FILE = "site_content.json"


class TextExtractor(HTMLParser):
    BLOCK_TAGS = {
        "br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4",
        "section", "article", "blockquote"
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if data:
            self.parts.append(data)

    def result(self):
        text = html.unescape("".join(self.parts))
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def fetch_json(url):
    for attempt in range(1, RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return json.loads(response.read().decode(charset, "replace"))
        except urllib.error.HTTPError as exc:
            # 400/404 commonly means the requested page is beyond the end.
            if exc.code in (400, 404):
                return None
            print(f"[retry {attempt}/{RETRIES}] HTTP {exc.code}: {url}")
        except Exception as exc:
            print(f"[retry {attempt}/{RETRIES}] {url}: {exc}")
        if attempt < RETRIES:
            time.sleep(2 * attempt)
    return None


def parse_html_content(raw_html):
    parser = TextExtractor()
    try:
        parser.feed(raw_html or "")
        parser.close()
    except Exception:
        pass
    return parser.result(), parser.links


def absolute_links(links, base_url):
    result = []
    seen = set()
    for link in links:
        link = html.unescape(link.strip())
        if not link or link.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        absolute = urljoin(base_url, link)
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            continue
        if absolute not in seen:
            seen.add(absolute)
            result.append(absolute)
    return result


def wp_items(kind):
    page = 1
    while True:
        url = (
            f"{WP_BASE}/{kind}?per_page={MAX_RESULTS}"
            f"&page={page}&_fields=id,date,modified,link,slug,status,title,content"
        )
        data = fetch_json(url)
        if not isinstance(data, list) or not data:
            break

        for item in data:
            if item.get("status") not in (None, "publish"):
                continue

            title_html = item.get("title", {}).get("rendered", "")
            title, _ = parse_html_content(title_html)

            body_html = item.get("content", {}).get("rendered", "")
            body, links = parse_html_content(body_html)

            article_url = item.get("link", "")
            yield {
                "source": "wordpress",
                "kind": kind[:-1] if kind.endswith("s") else kind,
                "id": item.get("id"),
                "title": title,
                "url": article_url,
                "slug": item.get("slug", ""),
                "published": item.get("date", ""),
                "modified": item.get("modified", ""),
                "text": body,
                "links": absolute_links(links, article_url or WP_BASE),
            }

        print(f"[WordPress] {kind}: page {page}, {len(data)} items")
        if len(data) < MAX_RESULTS:
            break
        page += 1
        time.sleep(DELAY)


def blogger_items():
    start_index = 1
    while True:
        data = fetch_json(BLOGGER_FEED.format(start_index))
        if not isinstance(data, dict):
            break

        feed = data.get("feed", {})
        entries = feed.get("entry", []) or []
        if not entries:
            break

        for entry in entries:
            content_html = entry.get("content", {}).get("$t", "")
            body, links = parse_html_content(content_html)

            title = entry.get("title", {}).get("$t", "")
            article_url = ""
            for link in entry.get("link", []):
                if link.get("rel") == "alternate":
                    article_url = link.get("href", "")
                    break

            yield {
                "source": "blogger",
                "kind": "post",
                "id": entry.get("id", {}).get("$t", ""),
                "title": html.unescape(title),
                "url": article_url,
                "published": entry.get("published", {}).get("$t", ""),
                "modified": entry.get("updated", {}).get("$t", ""),
                "text": body,
                "links": absolute_links(links, article_url or
                                        "https://stbstalker.alaaeldinee.com/"),
            }

        print(f"[Blogger] read {len(entries)} entries from index {start_index}")
        start_index += len(entries)
        if len(entries) < 150:
            break
        time.sleep(DELAY)


def main():
    items = []
    seen = set()
    errors = []

    sources = [
        ("WordPress posts", lambda: wp_items("posts")),
        ("WordPress pages", lambda: wp_items("pages")),
        ("Blogger posts", blogger_items),
    ]

    for label, factory in sources:
        print(f"\n=== {label} ===")
        try:
            for item in factory():
                identity = (
                    item.get("source", ""),
                    item.get("url") or item.get("id") or item.get("title", "")
                )
                if identity in seen:
                    continue
                seen.add(identity)
                items.append(item)
        except Exception as exc:
            errors.append({"source": label, "error": str(exc)})
            print(f"[ERROR] {label}: {exc}")

    items.sort(
        key=lambda x: (x.get("modified") or x.get("published") or ""),
        reverse=True
    )

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": [
            "https://stbemuiptvcodes.com/",
            "https://stbstalker.alaaeldinee.com/",
        ],
        "counts": {
            "total_items": len(items),
            "wordpress_posts": sum(
                x["source"] == "wordpress" and x["kind"] == "post" for x in items
            ),
            "wordpress_pages": sum(
                x["source"] == "wordpress" and x["kind"] == "page" for x in items
            ),
            "blogger_posts": sum(x["source"] == "blogger" for x in items),
        },
        "errors": errors,
        "items": items,
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, separators=(",", ":"))

    print("\n=== DONE ===")
    print(json.dumps(output["counts"], ensure_ascii=False, indent=2))
    print(f"Saved: {OUTPUT_FILE}")
    if errors:
        print("Some endpoints could not be read; see the 'errors' field in JSON.")


if __name__ == "__main__":
    main()
