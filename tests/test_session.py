from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from ascendingscraping.domain.domain import Disallowed
from ascendingscraping.domain.url import URL
from ascendingscraping.requests.session import Session


@pytest.fixture
def session():
    entry = SimpleNamespace(name="example")
    domain = Mock()
    domain.get.return_value = httpx.Response(200)

    allowlist = Mock()
    allowlist.entry_for.return_value = entry

    instance = Session.__new__(Session)
    instance.configuration = SimpleNamespace(allowlist=allowlist)
    instance.domains = {"example": domain}

    return instance, entry, domain, allowlist


def test_domain_returns_named_domain(session):
    instance, _, domain, _ = session

    assert instance.domain("example") is domain


def test_domain_raises_key_error_for_unknown_name(session):
    instance, _, _, _ = session

    with pytest.raises(KeyError, match="'missing' is not on the allowlist"):
        instance.domain("missing")


def test_domain_for_raises_disallowed_when_not_allowlisted(session):
    instance, _, _, allowlist = session
    allowlist.entry_for.return_value = None
    url = URL("https://other.example/page")

    with pytest.raises(Disallowed, match="not on the allowlist"):
        instance.domain_for(url)


def test_get_dispatches_to_domain_for_url(session):
    instance, _, domain, _ = session
    url = URL("https://example.com/page")
    expected_response = httpx.Response(200)
    domain.get.return_value = expected_response

    response = instance.get(url)

    assert response is expected_response
    domain.get.assert_called_once_with(url)
