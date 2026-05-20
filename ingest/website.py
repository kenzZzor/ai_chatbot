from __future__ import annotations

import argparse
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_FILE = BASE_DIR / "data" / "company_info.txt"
DEFAULT_ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml")


@dataclass(frozen=True)
class PageContent:
    url: str
    title: str
    text: str


def ingest_website(
    start_url: str,
    output_file: Path = DEFAULT_OUTPUT_FILE,
    max_pages: int = 20,
    timeout: float = 15.0,
) -> list[PageContent]:
    pages = crawl_website(start_url=start_url, max_pages=max_pages, timeout=timeout)
    write_knowledge_base(pages=pages, output_file=output_file)
    return pages


def crawl_website(start_url: str, max_pages: int = 20, timeout: float = 15.0) -> list[PageContent]:
    normalized_start_url = _normalize_url(start_url)
    base_domain = urlparse(normalized_start_url).netloc
    queue: deque[str] = deque([normalized_start_url])
    visited: set[str] = set()
    pages: list[PageContent] = []

    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": "CompanyRAGBot/1.0"},
    ) as client:
        while queue and len(pages) < max_pages:
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            response = _fetch_html(client, url)
            if response is None:
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            page_text = extract_clean_text(soup)
            if page_text:
                pages.append(
                    PageContent(
                        url=str(response.url),
                        title=_extract_title(soup),
                        text=page_text,
                    )
                )

            for link in _extract_internal_links(soup, str(response.url), base_domain):
                if link not in visited:
                    queue.append(link)

    return pages


def extract_clean_text(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "noscript", "svg", "canvas", "iframe", "form"]):
        tag.decompose()

    main_node = soup.find("main") or soup.find("article") or soup.body or soup
    text = main_node.get_text("\n", strip=True)
    lines = [_normalize_space(line) for line in text.splitlines()]
    lines = [line for line in lines if _is_useful_line(line)]
    return "\n".join(_deduplicate_keep_order(lines))


def write_knowledge_base(pages: list[PageContent], output_file: Path = DEFAULT_OUTPUT_FILE) -> None:
    if not pages:
        raise RuntimeError("No HTML pages were extracted. Knowledge base was not overwritten.")

    output_file.parent.mkdir(parents=True, exist_ok=True)
    blocks = []

    for page in pages:
        heading = page.title or page.url
        blocks.append(f"Источник: {page.url}\nРаздел: {heading}\n\n{page.text}")

    output_file.write_text("\n\n---\n\n".join(blocks).strip() + "\n", encoding="utf-8")


def _fetch_html(client: httpx.Client, url: str) -> httpx.Response | None:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return None

    content_type = response.headers.get("content-type", "").lower()
    if not any(item in content_type for item in DEFAULT_ALLOWED_CONTENT_TYPES):
        return None

    return response


def _extract_internal_links(soup: BeautifulSoup, current_url: str, base_domain: str) -> list[str]:
    links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue

        url = _normalize_url(urljoin(current_url, href))
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            continue
        if parsed.netloc != base_domain:
            continue
        if _looks_like_file(url):
            continue

        links.append(url)

    return _deduplicate_keep_order(links)


def _extract_title(soup: BeautifulSoup) -> str:
    if soup.title and soup.title.string:
        return _normalize_space(soup.title.string)

    heading = soup.find(["h1", "h2"])
    if heading:
        return _normalize_space(heading.get_text(" ", strip=True))

    return ""


def _normalize_url(url: str) -> str:
    clean_url, _ = urldefrag(url.strip())
    parsed = urlparse(clean_url if "://" in clean_url else f"https://{clean_url}")
    path = parsed.path.rstrip("/") or "/"
    return parsed._replace(path=path, query="").geturl()


def _normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_useful_line(line: str) -> bool:
    if len(line) < 3:
        return False
    if len(line.split()) == 1 and len(line) < 20:
        return False
    return True


def _looks_like_file(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(
        (
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".svg",
            ".pdf",
            ".zip",
            ".rar",
            ".doc",
            ".docx",
            ".xls",
            ".xlsx",
        )
    )


def _deduplicate_keep_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []

    for item in items:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract company knowledge base text from a website.")
    parser.add_argument("url", help="Company website URL.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_FILE, help="Output text file.")
    parser.add_argument("--max-pages", type=int, default=20, help="Maximum number of pages to crawl.")
    args = parser.parse_args()

    pages = ingest_website(start_url=args.url, output_file=args.output, max_pages=args.max_pages)
    print(f"Saved {len(pages)} pages to {args.output}")


if __name__ == "__main__":
    main()
