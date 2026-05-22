from unittest.mock import patch, MagicMock
import json
from analysis.analyzer import analyze_tender

def test_analyze_returns_dict():
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text=json.dumps({
        "summary": "Тестовый тендер",
        "score": 7,
        "risks": [],
        "requirements": [],
        "financial": {}
    }))]
    with patch("analysis.analyzer.anthropic.Anthropic") as MockClient:
        MockClient.return_value.messages.create.return_value = mock_response
        result = analyze_tender("Тест", "Документ тендера")
    assert isinstance(result, dict)
    assert "risks" in result
    assert "summary" in result
    assert "score" in result

def test_analyze_empty_text_returns_default():
    result = analyze_tender("", "")
    assert result["score"] == 0
    assert isinstance(result["risks"], list)
