import logging
import re
import requests
from typing import List, Optional, Tuple
from urllib.parse import urlparse
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TenderBot/1.0)"}

def download_document(url: str, timeout: int = 60) -> Optional[Tuple[bytes, str]]:
    """Returns (content, filename) or None if not a parseable document."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        resp.raise_for_status()
        ct = resp.headers.get("Content-Type", "")
        cd = resp.headers.get("Content-Disposition", "")

        # Extract filename from Content-Disposition
        fname_match = re.search(r'filename[^;=\n]*=(?:UTF-8\'\')?([^\n;"]+)', cd, re.IGNORECASE)
        filename = fname_match.group(1).strip().strip('"\'') if fname_match else ""
        filename = requests.utils.unquote(filename).lower()

        ext = ""
        for e in [".pdf", ".docx", ".doc"]:
            if filename.endswith(e):
                ext = e
                break

        # Skip non-document formats
        skip_exts = [".xlsx", ".xls", ".zip", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".sig", ".xml"]
        if any(filename.endswith(e) for e in skip_exts):
            logger.debug("Skipping non-document file: %s", filename)
            return None

        if ext or any(t in ct for t in ["pdf", "msword", "wordprocessingml", "application/octet-stream", "application/download"]):
            return resp.content, filename
        return None
    except requests.RequestException as e:
        logger.error("Download error for %s: %s", url, e)
        return None

def get_document_urls(tender_url: str) -> List[str]:
    docs_url = tender_url.replace("common-info.html", "documents.html")
    if docs_url == tender_url:
        return []
    try:
        resp = requests.get(docs_url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        urls = []
        for a in soup.select("a[href]"):
            href = a.get("href", "")
            if not href:
                continue
            href_lower = href.lower()
            if (any(href_lower.endswith(ext) for ext in [".pdf", ".doc", ".docx"])
                    or "filestore" in href_lower
                    or "file-download" in href_lower
                    or "filedownload" in href_lower):
                if href.startswith("http"):
                    urls.append(href)
                elif href.startswith("/"):
                    urls.append(f"https://zakupki.gov.ru{href}")
        return urls
    except requests.RequestException as e:
        logger.error("Documents page error for %s: %s", tender_url, e)
        return []

def detect_format(content: bytes, filename: str = "") -> str:
    if filename.endswith(".pdf") or content[:4] == b"%PDF":
        return "pdf"
    if filename.endswith(".docx") or filename.endswith(".doc"):
        return "docx"
    if content[:2] == b"PK":
        return "docx"
    return "unknown"
