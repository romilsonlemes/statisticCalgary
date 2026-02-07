import os
import re
import time
import urllib.parse
from typing import List, Optional, Tuple

import requests
from bs4 import BeautifulSoup
from tqdm import tqdm

BASE = "https://www.calgary.ca"
START_URL = "https://www.calgary.ca/communities/profiles.html"

OUT_DIR = "pdfs/calgary_community_pdfs"
PDF_LIST_PATH = "./txts/pdf_list.txt"

SLEEP_SECONDS = 0.3  # be polite to the server (avoid hammering)
TIMEOUT = 30
RETRIES = 3

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": (
            "Mozilla/5.0 (compatible; CalgaryProfilesDownloader/1.0; "
            "+https://www.calgary.ca/communities/profiles.html)"
        )
    }
)


def safe_filename(name: str) -> str:
    """Convert a title into a safe filename."""
    name = name.strip()
    name = re.sub(r"[^\w\s\-\/&]", "", name, flags=re.UNICODE)
    name = name.replace("/", "-")
    name = re.sub(r"\s+", "-", name)
    return name.lower()


def get_soup(url: str) -> BeautifulSoup:
    """Fetch a URL and return a BeautifulSoup parser, with retries."""
    last_err = None
    for _ in range(RETRIES):
        try:
            r = SESSION.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            return BeautifulSoup(r.text, "html.parser")
        except Exception as e:
            last_err = e
            time.sleep(1)
    raise RuntimeError(f"Failed to open {url}: {last_err}")


def absolute_url(href: str) -> str:
    """Build an absolute URL from a possibly-relative href."""
    return urllib.parse.urljoin(BASE, href)


def extract_community_page_links(profiles_url: str) -> List[str]:
    """
    Collect all community page links from the main profiles page.
    Keeps only /communities/profiles/*.html (excluding wards and helper pages).
    """
    soup = get_soup(profiles_url)
    links = set()

    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        if not href:
            continue

        full = absolute_url(href)

        if "/communities/profiles/" in full and full.endswith(".html"):
            if full.endswith("/profiles.html"):
                continue
            if full.endswith("/wards.html"):
                continue
            links.add(full)

    return sorted(links)


def find_pdf_link_on_community_page(community_url: str) -> Optional[Tuple[str, str]]:
    """
    Open a community page and try to find the PDF link.
    Returns (pdf_url, link_text) if found.
    """
    soup = get_soup(community_url)

    pdf_candidates = []
    for a in soup.select("a[href]"):
        href = a.get("href", "").strip()
        if not href:
            continue
        full = absolute_url(href)

        if full.lower().endswith(".pdf") and "/profiles/" in full:
            text = a.get_text(strip=True) or ""
            pdf_candidates.append((full, text))

    if not pdf_candidates:
        return None

    def score(item: Tuple[str, str]) -> int:
        url, text = item
        s = 0
        if "projection" in url.lower() or "projection" in text.lower():
            s -= 5
        if "/content/dam/" in url.lower():
            s += 2
        if text:
            s += 1
        return s

    pdf_candidates.sort(key=score, reverse=True)
    return pdf_candidates[0]


def download_file(url: str, out_path: str) -> None:
    """Download a file to disk (skip if it already exists), with retries."""
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
        return

    last_err = None
    for _ in range(RETRIES):
        try:
            with SESSION.get(url, stream=True, timeout=TIMEOUT) as r:
                r.raise_for_status()
                with open(out_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 256):
                        if chunk:
                            f.write(chunk)
            return
        except Exception as e:
            last_err = e
            time.sleep(1)

    raise RuntimeError(f"Failed to download {url}: {last_err}")


def write_pdf_list_file(output_dir: str, list_path: str) -> int:
    """
    Create or update ./txts/pdf_list.txt with the list of PDFs saved in output_dir.
    Writes one PDF path per line, sorted, using forward slashes.
    Returns the number of PDFs written.
    """
    os.makedirs(os.path.dirname(list_path), exist_ok=True)

    pdf_paths = []
    for root, _, files in os.walk(output_dir):
        for fn in files:
            if fn.lower().endswith(".pdf"):
                full_path = os.path.join(root, fn)
                rel_path = os.path.relpath(full_path, ".")
                rel_path = rel_path.replace("\\", "/")
                pdf_paths.append(rel_path)

    pdf_paths = sorted(set(pdf_paths))

    with open(list_path, "w", encoding="utf-8") as f:
        for p in pdf_paths:
            f.write(p + "\n")

    return len(pdf_paths)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    community_pages = extract_community_page_links(START_URL)
    print(f"Found {len(community_pages)} community pages.")

    downloaded = 0
    skipped = 0
    failed = 0

    for page_url in tqdm(community_pages, desc="Downloading PDFs"):
        time.sleep(SLEEP_SECONDS)

        try:
            pdf_info = find_pdf_link_on_community_page(page_url)
            if not pdf_info:
                failed += 1
                continue

            pdf_url, link_text = pdf_info

            if link_text:
                filename = safe_filename(link_text) + ".pdf"
            else:
                slug = page_url.rstrip("/").split("/")[-1].replace(".html", "")
                filename = safe_filename(slug) + ".pdf"

            out_path = os.path.join(OUT_DIR, filename)

            existed_before = os.path.exists(out_path) and os.path.getsize(out_path) > 0
            download_file(pdf_url, out_path)

            if existed_before:
                skipped += 1
            else:
                downloaded += 1

        except Exception:
            failed += 1

    # Create/update the pdf list file after downloads finish
    written = write_pdf_list_file(OUT_DIR, PDF_LIST_PATH)

    print("\nSummary:")
    print(f"  Downloaded: {downloaded}")
    print(f"  Already existed: {skipped}")
    print(f"  Failed: {failed}")
    print(f"  Output folder: {OUT_DIR}")
    print(f"  PDF list file updated: {PDF_LIST_PATH} ({written} PDFs)")


if __name__ == "__main__":
    main()
