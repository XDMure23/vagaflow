import json
from datetime import date, timedelta

from agent.discovery.jsonld import extract_jobposting, fetch_jobposting


def _html(post):
    return '<script type="application/ld+json">' + json.dumps({"@graph": [post]}) + "</script>"


def test_jobposting_extracts_complete_description():
    post = {"@type": "JobPosting", "title": "Coordenador de TI",
            "hiringOrganization": {"name": "Exemplo"},
            "description": "<p>Coordenar infraestrutura e serviços. " + "Gestão de redes e suporte. " * 13 + "</p>"}
    result = extract_jobposting(_html(post), expected_title="Coordenador de TI")
    assert result["company"] == "Exemplo"
    assert "Gestão de redes" in result["description"]


def test_expired_or_incomplete_posting_falls_back():
    post = {"@type": "JobPosting", "title": "Coordenador de TI",
            "description": "Pouco texto", "validThrough": (date.today() - timedelta(days=1)).isoformat()}
    assert extract_jobposting(_html(post)) is None


def test_only_known_https_career_hosts_are_fetched():
    calls = []
    assert fetch_jobposting("http://localhost/jobs/1", reader=lambda url: calls.append(url)) is None
    assert fetch_jobposting("https://evil-gupy.io/jobs/1", reader=lambda url: calls.append(url)) is None
    assert not calls
