import io
import logging
import pdfplumber
from docx import Document

logger = logging.getLogger(__name__)

def extract_text(content: bytes, fmt: str) -> str:
    if not content:
        return ""
    if fmt == "pdf":
        return _from_pdf(content)
    if fmt == "docx":
        return _from_docx(content)
    return ""

def _from_pdf(content: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return "\n".join(
                p.extract_text() for p in pdf.pages[:30] if p.extract_text()
            )
    except Exception as e:
        logger.debug("PDF parse error: %s", e)
        return ""

def _from_docx(content: bytes) -> str:
    try:
        doc = Document(io.BytesIO(content))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    except Exception as e:
        logger.debug("DOCX parse error: %s", e)
        return ""
