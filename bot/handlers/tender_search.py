import re
import logging
from typing import List, Optional
from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from tender.eis_client import TenderCriteria
from tender.gosplan_client import search_tenders
from tender.downloader import download_document, detect_format, get_document_urls
from tender.parser import extract_text
from analysis.analyzer import analyze_tender

router = Router()
logger = logging.getLogger(__name__)

class TenderStates(StatesGroup):
    waiting_criteria = State()
    showing_results = State()

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.set_state(TenderStates.waiting_criteria)
    await message.answer(
        "Привет! Я анализирую тендеры из ЕИС.\n\n"
        "Опиши что ищешь. Например:\n"
        "«Строительство здания по Москве, бюджет от 50 до 200 млн, срок подачи до 30 июня»\n\n"
        "Когда найду тендеры, просто напиши номер из списка — и получишь полный анализ."
    )

@router.message(TenderStates.waiting_criteria)
async def handle_criteria(message: Message, state: FSMContext):
    await message.answer("Ищу тендеры, подожди...")
    criteria = _parse_criteria(message.text or "")
    tenders = search_tenders(criteria)

    if criteria.exclude_keywords:
        def _matches_exclude(name: str, keywords: List[str]) -> bool:
            name_lower = name.lower()
            for kw in keywords:
                stem = kw[:-2] if len(kw) > 5 else kw
                if stem in name_lower:
                    return True
            return False
        tenders = [t for t in tenders if not _matches_exclude(t["name"], criteria.exclude_keywords)]

    tenders = _filter_active(tenders)

    if (criteria.require_advance or criteria.require_staged_payment) and tenders:
        await message.answer("Проверяю наличие аванса в документации, подожди...")
        tenders = _scan_advance(tenders)

    if not tenders:
        await message.answer("Тендеры не найдены. Попробуй изменить критерии.")
        return

    await state.update_data(tenders=tenders)
    await state.set_state(TenderStates.showing_results)

    shown = tenders[:10]
    lines = [f"Найдено {len(tenders)} актуальных тендеров, показываю первые {len(shown)}:\n"]
    for i, t in enumerate(shown, 1):
        name = t["name"][:80] + ("..." if len(t["name"]) > 80 else "")
        lines.append(f"{i}. {name}\n   💰 {t['price']}  📅 {t['deadline']}\n")
    lines.append("Напиши номер тендера для анализа.")
    await message.answer("\n".join(lines))

@router.message(TenderStates.showing_results)
async def handle_report_request(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    report_keywords = ["отчёт", "отчет", "анализ", "риски", "покажи", "итог"]
    is_plain_number = bool(re.fullmatch(r"\d+", text))

    if not is_plain_number and not any(kw in text.lower() for kw in report_keywords):
        await message.answer("Напиши номер тендера (например «3») или начни новый поиск через /start.")
        return

    data = await state.get_data()
    tenders = data.get("tenders", [])

    match = re.search(r"\d+", text)
    idx = (int(match.group()) - 1) if match else 0

    if not tenders or idx < 0 or idx >= len(tenders):
        await message.answer(f"Укажи номер от 1 до {len(tenders)}." if tenders else "Сначала найди тендеры через /start.")
        return

    tender = tenders[idx]
    await message.answer(f"Анализирую тендер №{idx + 1}...")

    doc_text = ""
    if tender.get("url"):
        texts = []
        for doc_url in get_document_urls(tender["url"])[:8]:
            result = download_document(doc_url, timeout=15)
            if result:
                doc_bytes, filename = result
                text = extract_text(doc_bytes, detect_format(doc_bytes, filename))
                if text.strip():
                    texts.append(text)
            if sum(len(t) for t in texts) >= 15000:
                break
        doc_text = "\n\n---\n\n".join(texts)[:20000]

    result = analyze_tender(tender["name"], doc_text)
    report = _format_report(tender, result)
    for chunk in _split_message(report):
        await message.answer(chunk, parse_mode="Markdown")

def _split_message(text: str, limit: int = 4000) -> List[str]:
    if len(text) <= limit:
        return [text]
    chunks = []
    while text:
        if len(text) <= limit:
            chunks.append(text)
            break
        split_at = text.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip("\n")
    return chunks

def _scan_advance(tenders: List[dict]) -> List[dict]:
    """Скачивает документы тендеров и оставляет только те, где упоминается аванс."""
    result = []
    for t in tenders:
        if not t.get("url"):
            continue
        try:
            doc_urls = get_document_urls(t["url"])[:5]
            for doc_url in doc_urls:
                res = download_document(doc_url)
                if not res:
                    continue
                doc_bytes, filename = res
                text = extract_text(doc_bytes, detect_format(doc_bytes, filename))
                if "аванс" in text.lower():
                    result.append(t)
                    break
        except Exception as e:
            logger.debug("Advance scan error for %s: %s", t.get("id"), e)
    return result

def _filter_active(tenders: List[dict]) -> List[dict]:
    from datetime import date
    today = date.today()
    result = []
    for t in tenders:
        dl = t.get("deadline", "")
        try:
            parts = dl.strip().split(".")
            if len(parts) == 3:
                d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
                if date(y, m, d) >= today:
                    result.append(t)
                continue
        except (ValueError, IndexError):
            pass
        result.append(t)
    return result

_REGION_STEMS = [
    (["москов", "подмосков"], "Московская область"),
    (["москв"], "Москва"),
    (["петербург", "питер", "спб"], "Санкт-Петербург"),
    (["калининград"], "Калининград"),
    (["екатеринбург"], "Екатеринбург"),
    (["новосибирск"], "Новосибирск"),
    (["краснодар"], "Краснодар"),
    (["казан"], "Казань"),
    (["нижн"], "Нижний Новгород"),
    (["самар"], "Самара"),
    (["ростов"], "Ростов-на-Дону"),
    (["уф"], "Уфа"),
    (["омск"], "Омск"),
    (["красноярск"], "Красноярск"),
    (["воронеж"], "Воронеж"),
]

def _parse_criteria(text: str) -> TenderCriteria:
    lower = text.lower()

    # Исключения: "не X", "исключить X", "без X", "кроме X"
    exclude_keywords: List[str] = []
    exclude_pattern = r"(?:не|исключ(?:ить|ая)|без|кроме)\s+([а-яёa-z]+(?:\s+[а-яёa-z]+)?)"
    clean = lower
    for m in re.finditer(exclude_pattern, lower):
        exclude_keywords.append(m.group(1).strip())
    clean = re.sub(exclude_pattern, "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()

    # Гео: "по Москве", "в Калининграде", "Московская область"
    regions: List[str] = []
    for stems, region_name in _REGION_STEMS:
        if any(stem in clean for stem in stems):
            regions.append(region_name)

    # Бюджет: "50-200 млн", "до 500 тысяч", "от 1 млн", "от 500 тыс до 2 млн"
    price_from, price_to = None, None

    def _to_rubles(amount: str, unit: str) -> int:
        n = float(amount.replace(",", "."))
        if "млн" in unit or "mil" in unit:
            return int(n * 1_000_000)
        if "тыс" in unit or "тысяч" in unit or "к" == unit.strip():
            return int(n * 1_000)
        return int(n)

    _num = r"(\d+(?:[.,]\d+)?)"
    _unit = r"(млн|тыс(?:яч)?)"
    _sep = r"\s*[-–—]\s*"

    # "500 тыс - 2 млн" — разные единицы
    mixed_m = re.search(_num + r"\s*" + _unit + _sep + _num + r"\s*" + _unit, clean)
    # "50-200 млн" — одна единица на оба числа
    same_m = re.search(_num + _sep + _num + r"\s*" + _unit, clean)
    # "от 50 до 200 млн" — одна единица на оба числа
    span_m = re.search(r"от\s*" + _num + r"\s+до\s+" + _num + r"\s*" + _unit, clean)

    if mixed_m:
        price_from = _to_rubles(mixed_m.group(1), mixed_m.group(2))
        price_to = _to_rubles(mixed_m.group(3), mixed_m.group(4))
    elif same_m:
        price_from = _to_rubles(same_m.group(1), same_m.group(3))
        price_to = _to_rubles(same_m.group(2), same_m.group(3))
    elif span_m:
        price_from = _to_rubles(span_m.group(1), span_m.group(3))
        price_to = _to_rubles(span_m.group(2), span_m.group(3))
    else:
        from_m = re.search(r"от\s+" + _num + r"\s*" + _unit, clean)
        if from_m:
            price_from = _to_rubles(from_m.group(1), from_m.group(2))
        to_m = re.search(r"до\s+" + _num + r"\s*" + _unit, clean)
        if to_m:
            price_to = _to_rubles(to_m.group(1), to_m.group(2))

    months_map = {
        "января": "01", "февраля": "02", "марта": "03", "апреля": "04",
        "мая": "05", "июня": "06", "июля": "07", "августа": "08",
        "сентября": "09", "октября": "10", "ноября": "11", "декабря": "12",
    }
    deadline: Optional[str] = None
    dm = re.search(r"до\s+(\d{1,2})\s+(" + "|".join(months_map.keys()) + ")", clean)
    if dm:
        deadline = f"{dm.group(1).zfill(2)}.{months_map[dm.group(2)]}.2026"

    require_advance = any(kw in clean for kw in ["аванс", "авансирован"])
    require_staged = any(kw in clean for kw in ["поэтапн", "этапн", "этапами"])

    # Убираем из поискового запроса слова, которые уже стали фильтрами,
    # чтобы не перегружать ЕИС и не получать ноль результатов
    subject = clean
    for stems, _ in _REGION_STEMS:
        for stem in stems:
            subject = re.sub(r'\w*' + re.escape(stem) + r'\w*', ' ', subject)
    subject = re.sub(r'\b(аванс\w*|этапн\w*|поэтапн\w*)\b', ' ', subject)
    subject = re.sub(r'\b(тендер\w*|закупк\w*|конкурс\w*|заявк\w*)\b', ' ', subject)
    subject = re.sub(r'\b(оплат\w*|област\w*|регион\w*|бюджет\w*)\b', ' ', subject)
    subject = re.sub(r'\b(по|в|и|с|для|из|все|любые|только|от|до)\b', ' ', subject)
    subject = re.sub(r'\s+', ' ', subject).strip()

    return TenderCriteria(
        query=subject[:150],
        price_from=price_from,
        price_to=price_to,
        submission_deadline=deadline,
        fz44=True,
        fz223="223" in clean,
        require_advance=require_advance,
        require_staged_payment=require_staged,
        exclude_keywords=exclude_keywords,
        regions=regions,
    )

def _format_report(tender: dict, analysis: dict) -> str:
    level_emoji = {"высокий": "🔴", "средний": "🟡", "низкий": "🟢"}
    risks_lines = []
    for r in analysis.get("risks", []):
        emoji = level_emoji.get(r.get("level", "").lower(), "⚪")
        risks_lines.append(
            f"{emoji} *{r.get('title', '')}* ({r.get('level', '')})\n"
            f"{r.get('description', '')}\n"
            f"💡 _{r.get('recommendation', '')}_"
        )

    fin = analysis.get("financial", {})
    advance_str = fin.get("advance", "—")
    if fin.get("advance_pct"):
        advance_str = f"да ({fin['advance_pct']})"
    payment_str = fin.get("payment_type", "—")
    if fin.get("payment_stages"):
        payment_str += f": {fin['payment_stages']}"
    fin_text = (
        f"НМЦК: {fin.get('nmck', '—')}\n"
        f"Аванс: {advance_str}\n"
        f"Оплата: {payment_str}\n"
        f"Обеспечение: {fin.get('security_pct', '—')}"
    ) if fin else "Нет данных"

    reqs = "\n".join(f"• {r}" for r in analysis.get("requirements", [])) or "Не указаны"

    return (
        f"📋 *Анализ тендера*\n\n"
        f"*{tender['name'][:100]}*\n\n"
        f"💰 {tender['price']}  📅 {tender['deadline']}\n\n"
        f"📝 *Резюме:*\n{analysis.get('summary', '—')}\n\n"
        f"⭐ *Привлекательность:* {analysis.get('score', '—')}/10\n\n"
        f"💵 *Финансы:*\n{fin_text}\n\n"
        f"📌 *Требования:*\n{reqs}\n\n"
        f"⚠️ *Риски:*\n" + ("\n\n".join(risks_lines) or "Рисков не выявлено") + "\n\n"
        f"🔗 {tender.get('url', '')}"
    )
