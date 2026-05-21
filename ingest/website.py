from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from pypdf import PdfReader
import trafilatura


DEFAULT_ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
)


@dataclass(frozen=True)
class PageContent:
    url: str
    title: str
    text: str
    canonical_url: str | None = None
    content_type: str = "text/html"
    raw_hash: str | None = None
    metadata: dict[str, object] | None = None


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
        robot_parser = _get_robot_parser(client, normalized_start_url)
        for sitemap_url in _get_sitemap_urls(client, normalized_start_url, base_domain):
            queue.append(sitemap_url)

        while queue and len(pages) < max_pages:
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)
            if robot_parser is not None and not robot_parser.can_fetch("CompanyRAGBot/1.0", url):
                continue

            response = _fetch_supported(client, url)
            if response is None:
                continue

            content_type = _response_content_type(response)
            content_type = _infer_content_type(str(response.url), content_type)
            if _is_html_content_type(content_type):
                soup = BeautifulSoup(response.text, "html.parser")
                metadata = extract_metadata(soup, str(response.url), content_type)
                metadata["headers"] = _safe_headers(response)
                page_text = extract_clean_text(soup, html=response.text, url=str(response.url))
                title = _extract_title(soup)
                canonical_url = metadata.get("canonical_url")
                raw_hash = _sha256_text(response.text)
            else:
                page_text = extract_file_text(response.content, content_type)
                metadata = {
                    "source_url": str(response.url),
                    "content_length": len(response.content),
                    "headers": _safe_headers(response),
                }
                title = _title_from_url(str(response.url))
                canonical_url = str(response.url)
                raw_hash = _sha256_bytes(response.content)

            if page_text:
                pages.append(
                    PageContent(
                        url=str(response.url),
                        canonical_url=str(canonical_url) if canonical_url else str(response.url),
                        title=title,
                        text=page_text,
                        content_type=content_type,
                        raw_hash=raw_hash,
                        metadata=metadata,
                    )
                )

            if _is_html_content_type(content_type):
                for link in _extract_internal_links(soup, str(response.url), base_domain):
                    if link not in visited:
                        queue.append(link)

    return pages


def extract_clean_text(soup: BeautifulSoup, html: str | None = None, url: str | None = None) -> str:
    if html:
        extracted = trafilatura.extract(
            html,
            url=url,
            include_comments=False,
            include_tables=True,
            favor_precision=True,
        )
        if extracted and len(extracted.strip()) >= 100:
            return extracted.strip()

    for tag in soup(["script", "style", "noscript", "svg", "canvas", "iframe", "form"]):
        tag.decompose()

    main_node = soup.find("main") or soup.find("article") or soup.body or soup
    text = main_node.get_text("\n", strip=True)
    lines = [_normalize_space(line) for line in text.splitlines()]
    lines = [line for line in lines if _is_useful_line(line)]
    return "\n".join(_deduplicate_keep_order(lines))


def extract_metadata(soup: BeautifulSoup, url: str, content_type: str) -> dict[str, object]:
    canonical = soup.find("link", rel=lambda value: value and "canonical" in value)
    headings = [
        _normalize_space(node.get_text(" ", strip=True))
        for node in soup.find_all(["h1", "h2", "h3"])
        if node.get_text(" ", strip=True)
    ][:50]

    metadata: dict[str, object] = {
        "source_url": url,
        "canonical_url": urljoin(url, canonical["href"]) if canonical and canonical.get("href") else url,
        "content_type": content_type,
        "title": _extract_title(soup),
        "description": _meta_content(soup, name="description"),
        "keywords": _meta_content(soup, name="keywords"),
        "og_title": _meta_content(soup, property_="og:title"),
        "og_description": _meta_content(soup, property_="og:description"),
        "og_type": _meta_content(soup, property_="og:type"),
        "headings": headings,
        "image_alts": _extract_image_alts(soup),
        "json_ld": _extract_json_ld(soup),
    }
    return {key: value for key, value in metadata.items() if value not in (None, "", [])}


def extract_file_text(content: bytes, content_type: str) -> str:
    if "pdf" in content_type:
        return _extract_pdf_text(content)
    if "wordprocessingml.document" in content_type:
        return _extract_docx_text(content)
    return ""


def _fetch_supported(client: httpx.Client, url: str) -> httpx.Response | None:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError:
        return None

    content_type = _response_content_type(response)
    content_type = _infer_content_type(str(response.url), content_type)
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
        if _looks_like_unsupported_file(url):
            continue

        links.append(url)

    for node in soup.find_all("link", rel=True, href=True):
        rel_values = {str(value).lower() for value in node.get("rel", [])}
        if not rel_values.intersection({"next", "prev", "canonical", "alternate"}):
            continue
        url = _normalize_url(urljoin(current_url, node["href"]))
        parsed = urlparse(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc == base_domain:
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
    query = _normalize_query(parsed.query)
    return parsed._replace(path=path, query=query).geturl()


def _normalize_query(query: str) -> str:
    if not query:
        return ""

    tracking_prefixes = ("utm_",)
    tracking_names = {"fbclid", "gclid", "yclid", "mc_cid", "mc_eid"}
    pairs = []
    for key, value in parse_qsl(query, keep_blank_values=False):
        lowered = key.lower()
        if lowered in tracking_names or lowered.startswith(tracking_prefixes):
            continue
        pairs.append((key, value))
    return urlencode(pairs)


def _normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_useful_line(line: str) -> bool:
    if len(line) < 3:
        return False
    if len(line.split()) == 1 and len(line) < 20:
        return False
    return True


def _looks_like_unsupported_file(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(
        (
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".svg",
            ".zip",
            ".rar",
            ".xls",
            ".xlsx",
        )
    )


def _get_robot_parser(client: httpx.Client, start_url: str) -> RobotFileParser | None:
    parsed = urlparse(start_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        response = client.get(robots_url)
        if response.status_code >= 400:
            return None
    except httpx.HTTPError:
        return None

    parser = RobotFileParser()
    parser.set_url(robots_url)
    parser.parse(response.text.splitlines())
    return parser


def _get_sitemap_urls(client: httpx.Client, start_url: str, base_domain: str) -> list[str]:
    parsed = urlparse(start_url)
    sitemap_url = f"{parsed.scheme}://{parsed.netloc}/sitemap.xml"
    return _read_sitemap_urls(client, sitemap_url, base_domain, seen=set())


def _read_sitemap_urls(
    client: httpx.Client,
    sitemap_url: str,
    base_domain: str,
    seen: set[str],
) -> list[str]:
    if sitemap_url in seen:
        return []
    seen.add(sitemap_url)

    try:
        response = client.get(sitemap_url)
        if response.status_code >= 400:
            return []
    except httpx.HTTPError:
        return []

    content_type = response.headers.get("content-type", "").lower()
    if "xml" not in content_type and not response.text.lstrip().startswith("<?xml"):
        return []

    try:
        root = ET.fromstring(response.text)
    except ET.ParseError:
        return []

    urls: list[str] = []
    for node in root.iter():
        if not node.tag.endswith("loc") or not node.text:
            continue
        url = _normalize_url(node.text)
        parsed_url = urlparse(url)
        if parsed_url.netloc != base_domain:
            continue
        if parsed_url.path.lower().endswith(".xml"):
            urls.extend(_read_sitemap_urls(client, url, base_domain, seen))
        elif not _looks_like_unsupported_file(url):
            urls.append(url)
    return _deduplicate_keep_order(urls)


def _response_content_type(response: httpx.Response) -> str:
    return response.headers.get("content-type", "").split(";", maxsplit=1)[0].strip().lower()


def _infer_content_type(url: str, content_type: str) -> str:
    path = urlparse(url).path.lower()
    if path.endswith(".pdf"):
        return "application/pdf"
    if path.endswith(".docx"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return content_type


def _is_html_content_type(content_type: str) -> bool:
    return content_type in {"text/html", "application/xhtml+xml"}


def _safe_headers(response: httpx.Response) -> dict[str, str]:
    allowed = {"etag", "last-modified", "content-type", "content-length"}
    return {key: value for key, value in response.headers.items() if key.lower() in allowed}


def _meta_content(soup: BeautifulSoup, name: str | None = None, property_: str | None = None) -> str | None:
    attrs = {"name": name} if name else {"property": property_}
    node = soup.find("meta", attrs=attrs)
    if not node or not node.get("content"):
        return None
    return _normalize_space(str(node["content"]))


def _extract_json_ld(soup: BeautifulSoup) -> list[object]:
    items: list[object] = []
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            items.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return items[:20]


def _extract_image_alts(soup: BeautifulSoup) -> list[str]:
    values: list[str] = []
    for image in soup.find_all("img"):
        text = image.get("alt") or image.get("title")
        if text:
            values.append(_normalize_space(str(text)))
    return _deduplicate_keep_order([value for value in values if value])[:100]


def _extract_pdf_text(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    parts = [page.extract_text() or "" for page in reader.pages[:200]]
    return "\n\n".join(part.strip() for part in parts if part.strip())


def _extract_docx_text(content: bytes) -> str:
    document = DocxDocument(io.BytesIO(content))
    paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
    table_cells = []
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                table_cells.append(" | ".join(cells))
    return "\n\n".join(paragraphs + table_cells)


def _title_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/").rsplit("/", maxsplit=1)[-1]
    return path or url


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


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
    parser = argparse.ArgumentParser(description="Extract company knowledge base pages from a website.")
    parser.add_argument("url", help="Company website URL.")
    parser.add_argument("--max-pages", type=int, default=20, help="Maximum number of pages to crawl.")
    args = parser.parse_args()

    pages = crawl_website(start_url=args.url, max_pages=args.max_pages)
    print(f"Extracted {len(pages)} pages")


if __name__ == "__main__":
    main()
