import logging
import requests
from bs4 import BeautifulSoup
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional
from urllib.parse import urlparse, parse_qs

logger = logging.getLogger(__name__)

@dataclass
class TenderCriteria:
    query: str
    price_from: Optional[int] = None
    price_to: Optional[int] = None
    submission_deadline: Optional[str] = None  # формат DD.MM.YYYY
    fz44: bool = True
    fz223: bool = False
    require_advance: bool = False
    require_staged_payment: bool = False
    exclude_keywords: List[str] = field(default_factory=list)
    regions: List[str] = field(default_factory=list)

BASE_URL = "https://zakupki.gov.ru/epz/order/extendedsearch/results.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
    "Accept-Language": "ru-RU,ru;q=0.9",
}

def search_tenders(criteria: TenderCriteria) -> List[dict]:
    params = {
        "searchString": criteria.query,
        "morphologyMode": "false",
        "pageNumber": "1",
        "sortDirection": "false",
        "recordsPerPage": "_20",
        "showLotsInfoHidden": "false",
    }
    if criteria.fz44:
        params["fz44"] = "on"
    if criteria.fz223:
        params["fz223"] = "on"
    if criteria.price_from:
        params["priceFrom"] = str(criteria.price_from)
    if criteria.price_to:
        params["priceTo"] = str(criteria.price_to)
    params["submissionCloseDateFrom"] = date.today().strftime("%d.%m.%Y")
    if criteria.submission_deadline:
        params["submissionCloseDateTo"] = criteria.submission_deadline
    # Регион добавляем в строку поиска — работает через полнотекстовый поиск ЕИС
    # Аванс/поэтапную НЕ добавляем: эти слова в названиях тендеров не встречаются,
    # условия оплаты раскрываются только в документации (проверяется в отчёте)
    if criteria.regions:
        region_str = " ".join(criteria.regions)
        base = criteria.query.strip()
        params["searchString"] = (base + " " + region_str).strip()

    try:
        resp = requests.get(BASE_URL, params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error("ЕИС error: %s", e)
        return []

    return _parse_results(resp.text)

def _parse_results(html: str) -> List[dict]:
    soup = BeautifulSoup(html, "html.parser")
    tenders = []

    for card in soup.select(".search-registry-entry-block"):
        try:
            link_el = card.select_one(".registry-entry__header-mid__number a")
            # Tender subject is in the first .registry-entry__body-value (Объект закупки)
            name_el = card.select_one(".registry-entry__body-value")
            price_el = card.select_one(".price-block__value")

            # Deadline is the last .data-block__value (after "Окончание подачи заявок")
            date_els = card.select(".data-block__value")
            deadline = date_els[-1].text.strip() if date_els else ""

            if not link_el:
                continue

            href = link_el.get("href", "")

            # Extract ID from URL query params using urlparse
            tender_id = ""
            parsed = urlparse(href)
            qs = parse_qs(parsed.query)
            if "regNumber" in qs:
                tender_id = qs["regNumber"][0]
            elif "id" in qs:
                tender_id = qs["id"][0]

            # Build full URL: href may already be absolute or relative
            if href.startswith("http"):
                url = href
            elif href.startswith("/"):
                url = f"https://zakupki.gov.ru{href}"
            else:
                url = href

            name = name_el.text.strip() if name_el else link_el.text.strip()

            tenders.append({
                "id": tender_id,
                "name": name,
                "price": price_el.text.strip() if price_el else "Не указана",
                "deadline": deadline,
                "url": url,
            })
        except Exception as e:
            logger.debug("Parse error: %s", e)
            continue

    return tenders
