import json
import logging
import anthropic
from typing import Dict, Any

from config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Ты эксперт по государственным закупкам России (44-ФЗ и 223-ФЗ).
Анализируй тендерную документацию и возвращай строго валидный JSON без пояснений:
{
  "summary": "краткое резюме 2-3 предложения",
  "score": <число 1-10>,
  "risks": [
    {"title": "...", "level": "высокий|средний|низкий", "description": "...", "recommendation": "..."}
  ],
  "requirements": ["лицензия 1", "СРО", "..."],
  "financial": {
    "nmck": "сумма контракта",
    "advance": "да/нет/не указано",
    "advance_pct": "процент аванса или null",
    "payment_type": "единовременно|поэтапно|не указано",
    "payment_stages": "описание этапов оплаты или null",
    "security_pct": "процент обеспечения или не указано"
  }
}
Правила для поля advance: если в документации явно упоминается аванс или авансирование — "да". Если явно написано что аванс не предусмотрен — "нет". Если информация отсутствует — "не указано".
Правила для advance_pct: указывай процент ТОЛЬКО если он явно написан в документе (например "аванс 30%"). Иначе null."""

_DEFAULT = {"summary": "Документация не найдена.", "score": 0, "risks": [], "requirements": [], "financial": {}}

def analyze_tender(tender_name: str, document_text: str) -> Dict[str, Any]:
    if not document_text.strip():
        return dict(_DEFAULT)

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    user_msg = f"Тендер: {tender_name}\n\nДокументация:\n{document_text[:20000]}"

    try:
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = resp.content[0].text
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1:
            raw = raw[start:end + 1]
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Claude returned non-JSON response")
        return {"summary": resp.content[0].text, "score": 0, "risks": [], "requirements": [], "financial": {}}
    except Exception as e:
        logger.error("Analyzer error: %s", e)
        return {"summary": f"Ошибка анализа: {e}", "score": 0, "risks": [], "requirements": [], "financial": {}}
