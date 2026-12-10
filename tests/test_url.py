import pytest

from ascendingscraping.domain.url import URL


def test_url_fields_parse_as_expected():
    u = URL("https://learn.microsoft.com/api/search").with_params(
        {"search": "a b", "$top": 3}
    )

    assert u.host == "learn.microsoft.com"
    assert u.origin == "https://learn.microsoft.com"
    assert u.path_and_query == "/api/search?search=a+b&%24top=3"

    with pytest.raises(ValueError):
        URL("ftp://x.org/")
