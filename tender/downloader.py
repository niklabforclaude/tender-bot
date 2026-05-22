import logging
import requests
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TenderBot/1.0)"}

def download_document(url: str, timeout: int = 60) -> Optional[bytes]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        resp.raise_for_status()
        ct = resp.headers.get("Content-Type", "")
        if any(t in ct for t in ["pdf", "word", "octet-stream", "msword", "openxml"]):
            return resp.content
        return None
    except requests.RequestException as e:
        logger.error("Download error for %s: %s", url, e)
        return None

def detect_format(content: bytes) -> str:
    if content[:4] == b"%PDF":
        return "pdf"
    if content[:2] == b"PK":
        return "docx"
    return "unknown"
