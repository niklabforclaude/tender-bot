import pytest
from tender.eis_client import search_tenders, TenderCriteria, _parse_results

# ---------------------------------------------------------------------------
# Offline unit tests — no network required
# ---------------------------------------------------------------------------

SAMPLE_HTML = """
<div class="search-registry-entry-block">
  <div class="registry-entry__header-mid__number">
    <a href="https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber=0372100038724000029">
      № 0372100038724000029
    </a>
  </div>
  <div class="registry-entry__body">
    <div class="registry-entry__body-value">Строительство производственного здания</div>
  </div>
  <div class="price-block">
    <span class="price-block__value">50 000 000,00</span>
  </div>
  <div class="data-block">
    <span class="data-block__value">30.06.2026</span>
  </div>
</div>
"""

def test_parse_results_extracts_fields():
    results = _parse_results(SAMPLE_HTML)
    assert len(results) == 1
    t = results[0]
    assert t["id"] == "0372100038724000029"
    assert "Строительство" in t["name"]
    assert t["price"] == "50 000 000,00"
    assert t["url"].startswith("https://")

def test_parse_results_empty_html():
    results = _parse_results("<html><body></body></html>")
    assert results == []

def test_parse_results_missing_price():
    html = """
    <div class="search-registry-entry-block">
      <div class="registry-entry__header-mid__number">
        <a href="https://zakupki.gov.ru/epz/order/notice/ea44/view/common-info.html?regNumber=123">№ 123</a>
      </div>
    </div>
    """
    results = _parse_results(html)
    assert len(results) == 1
    assert results[0]["price"] == "Не указана"

# ---------------------------------------------------------------------------
# Integration tests — require live internet access to zakupki.gov.ru
# ---------------------------------------------------------------------------

@pytest.mark.integration
def test_search_returns_list():
    criteria = TenderCriteria(query="строительство здания")
    result = search_tenders(criteria)
    assert isinstance(result, list)

@pytest.mark.integration
def test_tender_has_required_fields():
    criteria = TenderCriteria(query="строительство здания")
    result = search_tenders(criteria)
    if result:
        t = result[0]
        assert "id" in t
        assert "name" in t
        assert "price" in t
        assert "url" in t

# ---------------------------------------------------------------------------
# Downloader tests
# ---------------------------------------------------------------------------

from tender.downloader import download_document, detect_format

@pytest.mark.integration
def test_download_returns_bytes_or_none():
    result = download_document("https://httpbin.org/bytes/16")
    assert result is None or isinstance(result, bytes)

def test_detect_pdf():
    assert detect_format(b"%PDF-1.4 content") == "pdf"

def test_detect_docx():
    assert detect_format(b"PK\x03\x04 content") == "docx"
