import re
import logging
from typing import List, Optional
from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from tender.eis_client import search_tenders, TenderCriteria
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
        "«Строительство производственного здания, бюджет 50-200 млн, "
        "СРО на строительство, срок подачи до 30 июня»\n\n"
        "Когда найду тендеры, напиши «отчёт 1» (номер из списка) для анализа."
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
    lines.append("Напиши «отчёт N» для анализа нужного тендера.")
    await message.answer("\n".join(lines))

@router.message(TenderStates.showing_results)
async def handle_report_request(message: Message, state: FSMContext):
    text = (message.text or "").lower().strip()
    report_keywords = ["отчёт", "отчет", "анализ", "риски", "покажи", "итог"]

    if not any(kw in text for kw in report_keywords):
        await message.answer("Напиши «отчёт N» (например «отчёт 2») или начни новый поиск через /start.")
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
        for doc_url in get_document_urls(tender["url"])[:5]:
            doc_bytes = download_document(doc_url)
            if doc_bytes:
                doc_text = extract_text(doc_bytes, detect_format(doc_bytes))
                if doc_text.strip():
                    break

    result = analyze_tender(tender["name"], doc_text)
    await message.answer(_format_report(tender, result), parse_mode="Markdown")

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

def _parse_criteria(text: str) -> TenderCriteria:
    lower = text.lower()

    # Извлекаем слова-исключения: "не X", "исключить X", "без X", "кроме X"
    exclude_keywords: List[str] = []
    exclude_pattern = r"(?:не|исключ(?:ить|ая)|без|кроме)\s+([а-яёa-z]+(?:\s+[а-яёa-z]+)?)"
    clean = lower
    for m in re.finditer(exclude_pattern, lower):
        exclude_keywords.append(m.group(1).strip())
    # Убираем конструкции исключения из поискового запроса
    clean = re.sub(exclude_pattern, "", clean)
    clean = re.sub(r"\s+", " ", clean).strip()

    price_from, price_to = None, None
    price_match = re.search(r"(\d+)\s*[-–—]\s*(\d+)\s*млн", clean)
    if price_match:
        price_from = int(price_match.group(1)) * 1_000_000
        price_to = int(price_match.group(2)) * 1_000_000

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
    require_staged = any(kw in clean for kw in ["поэтапн", "этапами", "поэтапная оплата"])

    return TenderCriteria(
        query=clean[:150],
        price_from=price_from,
        price_to=price_to,
        submission_deadline=deadline,
        fz44=True,
        fz223="223" in clean,
        require_advance=require_advance,
        require_staged_payment=require_staged,
        exclude_keywords=exclude_keywords,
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
