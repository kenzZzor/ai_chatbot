from __future__ import annotations

import argparse
import hashlib
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from ingest.sync import SyncStats, sync_pages_to_database
from ingest.website import PageContent, extract_clean_text, extract_metadata


DEFAULT_HH_EMPLOYER_ID = "3943302"
DEFAULT_HH_AREA = "160"
DEFAULT_HH_BASE_URL = "https://almaty.hh.kz"


def sync_hh_employer_to_database(
    employer_id: str = DEFAULT_HH_EMPLOYER_ID,
    area: str = DEFAULT_HH_AREA,
    max_vacancies: int = 20,
) -> SyncStats:
    pages = fetch_hh_employer_pages(
        employer_id=employer_id,
        area=area,
        max_vacancies=max_vacancies,
    )
    return sync_pages_to_database(
        start_url=f"{DEFAULT_HH_BASE_URL}/search/vacancy?employer_id={employer_id}&area={area}",
        pages=pages,
        source_type="hh",
        source_name=f"hh employer {employer_id}",
    )


def fetch_hh_employer_pages(
    employer_id: str,
    area: str,
    max_vacancies: int,
) -> list[PageContent]:
    search_url = f"{DEFAULT_HH_BASE_URL}/search/vacancy?employer_id={employer_id}&area={area}"
    headers = {"User-Agent": "Mozilla/5.0 CompanyRAGBot/1.0"}
    pages: list[PageContent] = []

    with httpx.Client(timeout=20.0, follow_redirects=True, headers=headers) as client:
        response = client.get(search_url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        vacancy_links = _extract_vacancy_links(soup, search_url)[:max_vacancies]
        summary_text = _build_summary_text(soup, search_url, vacancy_links)
        pages.append(
            PageContent(
                url=search_url,
                canonical_url=search_url,
                title=_title(soup) or "Вакансии компании на hh.kz",
                text=summary_text,
                content_type="text/html",
                raw_hash=_sha256(response.text),
                metadata={
                    "source": "hh.kz",
                    "employer_id": employer_id,
                    "area": area,
                    "vacancy_count": len(vacancy_links),
                    "vacancy_links": vacancy_links,
                },
            )
        )

        for link in vacancy_links:
            vacancy = _fetch_vacancy_page(client, link)
            if vacancy:
                pages.append(vacancy)

    return pages


def _extract_vacancy_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    links: list[str] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        href = urljoin(base_url, anchor["href"])
        if "/vacancy/" not in href:
            continue
        clean = href.split("?", maxsplit=1)[0]
        if clean in seen:
            continue
        seen.add(clean)
        links.append(clean)
    return links


def _build_summary_text(soup: BeautifulSoup, url: str, vacancy_links: list[str]) -> str:
    title = _title(soup) or "Вакансии компании SAMRUK Trade на hh.kz"
    description = ""
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        description = str(meta["content"])

    names: list[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        text = " ".join(anchor.get_text(" ", strip=True).split())
        if "/vacancy/" in href and text and text not in names:
            names.append(text)

    parts = [
        f"Источник: {url}",
        f"Раздел: {title}",
        description,
        "Актуальные вакансии:",
        "\n".join(f"- {name}" for name in names),
        "Ссылки на вакансии:",
        "\n".join(vacancy_links),
    ]
    return "\n\n".join(part for part in parts if part).strip()


def _fetch_vacancy_page(client: httpx.Client, url: str) -> PageContent | None:
    response = client.get(url)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    metadata = extract_metadata(soup, str(response.url), "text/html")
    text = extract_clean_text(soup, html=response.text, url=str(response.url))
    title = _title(soup) or str(metadata.get("title") or "Вакансия на hh.kz")
    if not text:
        return None
    return PageContent(
        url=str(response.url),
        canonical_url=str(response.url).split("?", maxsplit=1)[0],
        title=title,
        text=text,
        content_type="text/html",
        raw_hash=_sha256(response.text),
        metadata={"source": "hh.kz", **metadata},
    )


def _title(soup: BeautifulSoup) -> str:
    if soup.title and soup.title.string:
        return " ".join(soup.title.string.split())
    heading = soup.find(["h1", "h2"])
    return " ".join(heading.get_text(" ", strip=True).split()) if heading else ""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync hh.kz employer vacancies into PostgreSQL.")
    parser.add_argument("--employer-id", default=DEFAULT_HH_EMPLOYER_ID)
    parser.add_argument("--area", default=DEFAULT_HH_AREA)
    parser.add_argument("--max-vacancies", type=int, default=20)
    args = parser.parse_args()

    stats = sync_hh_employer_to_database(
        employer_id=args.employer_id,
        area=args.area,
        max_vacancies=args.max_vacancies,
    )
    print(stats)


if __name__ == "__main__":
    main()
