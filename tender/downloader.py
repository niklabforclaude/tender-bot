import logging
import requests
from typing import List, Optional
from urllib.parse import urlparse
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TenderBot/1.0)"}

def download_document(url: str, timeout: int = 60) -> Optional[bytes]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        resp.raise_for_status()
        ct = resp.headers.get("Content-Type", "")
        cd = resp.headers.get("Content-Disposition", "")
        if any(t in ct for t in ["pdf", "word", "octet-stream", "msword", "openxml", "download"]):
            return resp.content
        if any(cd.lower().endswith(ext) for ext in [".pdf", ".doc", ".docx", '"']):
            return resp.content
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

def detect_format(content: bytes) -> str:
    if content[:4] == b"%PDF":
        return "pdf"
    if content[:2] == b"PK":
        return "docx"
    return "unknown"
