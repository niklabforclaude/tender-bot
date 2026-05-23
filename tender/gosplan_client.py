import logging
import requests
from datetime import date, datetime
from typing import List, Optional

from tender.eis_client import TenderCriteria

logger = logging.getLogger(__name__)

BASE_URL = "https://v2test.gosplan.info"
HEADERS = {"Accept": "application/json"}

REGION_CODES = {
    "Москва": 77,
    "Московская область": 50,
    "Санкт-Петербург": 78,
    "Калининград": 39,
    "Екатеринбург": 66,
    "Новосибирск": 54,
    "Краснодар": 23,
    "Казань": 16,
    "Нижний Новгород": 52,
    "Самара": 63,
    "Ростов-на-Дону": 61,
    "Уфа": 2,
    "Омск": 55,
    "Красноярск": 24,
    "Воронеж": 36,
}

# Маппинг purchase_type → сегмент URL zakupki.gov.ru
PURCHASE_TYPE_URL = {
    "epNotificationEA44": "ea44",
    "epNotificationEA20": "ea20",
    "epNotificationEF2020": "ef2020",
    "epNotificationEOK2020": "eok2020",
    "epNotificationOK504": "ok504",
    "epNotificationZK504": "zk504",
    "epNotificationK31": "k31",
}


def search_tenders(criteria: TenderCriteria) -> List[dict]:
    region_codes = [REGION_CODES[r] for r in criteria.regions if r in REGION_CODES]

    # Если указано несколько регионов — делаем отдельный запрос на каждый и объединяем
    if len(region_codes) > 1:
        seen = set()
        results = []
        for code in region_codes:
            for t in _fetch(criteria, code):
                if t["id"] not in seen:
                    seen.add(t["id"])
                    results.append(t)
        return results

    return _fetch(criteria, region_codes[0] if region_codes else None)


def _fetch(criteria: TenderCriteria, region_code: Optional[int]) -> List[dict]:
    params = {
        "limit": 50,
        "stage": 1,
        "collecting_finished_after": date.today().isoformat(),
    }

    if criteria.query.strip():
        params["object_info"] = criteria.query

    if criteria.price_from:
        params["max_price_ge"] = criteria.price_from
    if criteria.price_to:
        params["max_price_le"] = criteria.price_to

    if region_code:
        params["region"] = region_code

    if criteria.submission_deadline:
        parts = criteria.submission_deadline.split(".")
        if len(parts) == 3:
            params["collecting_finished_before"] = f"{parts[2]}-{parts[1]}-{parts[0]}"

    try:
        resp = requests.get(f"{BASE_URL}/fz44/purchases", params=params, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        return [_normalize(t) for t in resp.json()]
    except requests.RequestException as e:
        logger.error("ГосПлан API error: %s", e)
        return []


def _normalize(t: dict) -> dict:
    purchase_number = t.get("purchase_number", "")
    purchase_type = t.get("purchase_type", "")
    url_segment = PURCHASE_TYPE_URL.get(purchase_type, "ea44")
    url = f"https://zakupki.gov.ru/epz/order/notice/{url_segment}/view/common-info.html?regNumber={purchase_number}"

    deadline = t.get("collecting_finished_at", "")
    try:
        deadline = datetime.fromisoformat(deadline).strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        pass

    price = t.get("max_price")
    if price:
        price_str = f"{price:,.2f} ₽".replace(",", " ")
    else:
        price_str = "Не указана"

    return {
        "id": purchase_number,
        "name": t.get("object_info", ""),
        "price": price_str,
        "deadline": deadline,
        "url": url,
    }
