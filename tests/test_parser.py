from tender.parser import extract_text

def test_empty_bytes_returns_empty_string():
    assert extract_text(b"", "pdf") == ""

def test_unknown_format_returns_empty_string():
    assert extract_text(b"random", "unknown") == ""

def test_returns_string_type():
    result = extract_text(b"", "docx")
    assert isinstance(result, str)
