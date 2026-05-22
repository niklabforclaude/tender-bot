from tender.eis_client import search_tenders, TenderCriteria

def test_search_returns_list():
    criteria = TenderCriteria(query="строительство здания")
    result = search_tenders(criteria)
    assert isinstance(result, list)

def test_tender_has_required_fields():
    criteria = TenderCriteria(query="строительство здания")
    result = search_tenders(criteria)
    if result:
        t = result[0]
        assert "id" in t
        assert "name" in t
        assert "price" in t
        assert "url" in t
