from urllib.parse import parse_qs, urlparse

import pytest

from agent.browser.search import (build_url, is_remote_location,
                                  matches_required_city, matches_search_scope,
                                  matches_target_location)
from agent.config import SearchConfig, Settings


@pytest.mark.parametrize('location,accepted', [
    ('São Paulo, São Paulo, Brasil (Híbrido)', True),
    ('Sao Paulo, Brazil', True),
    ('São Paulo (Presencial)', True),
    ('São Paulo e Região', False),
    ('Estado de São Paulo, Brasil', False),
    ('Guarulhos, São Paulo, Brasil', False),
    ('Osasco, São Paulo, Brasil', False),
    ('Brasil (Remoto)', False),
    ('', False),
])
def test_city_restriction(location, accepted):
    assert matches_required_city(location, 'São Paulo') is accepted


def test_capital_search_has_no_remote_or_radius():
    config = SearchConfig(required_city='São Paulo', remote=False, hybrid=True, on_site=True)
    query = parse_qs(urlparse(build_url('Coordenador de TI', 'São Paulo', config)).query)
    assert query['f_WT'] == ['1,3']
    assert query['geoId'] == ['104746682']
    assert 'distance' not in query


def test_remote_is_excluded_even_with_city_name():
    assert is_remote_location('São Paulo, Brasil (Remoto)')
    assert is_remote_location('São Paulo (Remote)')
    assert not is_remote_location('São Paulo, Brasil (Híbrido)')


def test_capital_and_brazil_remote_are_separate_searches():
    config = SearchConfig(locations=['São Paulo, São Paulo, Brasil', 'Brasil'],
                          required_city='São Paulo', remote=True, hybrid=True, on_site=True)
    capital = parse_qs(urlparse(build_url('Coordenador de TI', config.locations[0], config)).query)
    remote = parse_qs(urlparse(build_url('Coordenador de TI', config.locations[1], config)).query)
    assert capital['geoId'] == ['104746682']
    assert capital['f_WT'] == ['1,3']
    assert remote['location'] == ['Brasil']
    assert 'geoId' not in remote
    assert remote['f_WT'] == ['2']
    assert matches_search_scope('São Paulo, SP (Híbrido)', config.locations[0], config)
    assert not matches_search_scope('Barueri, SP (Presencial)', config.locations[0], config)
    assert matches_search_scope('Brasil (Remoto)', config.locations[1], config)
    assert not matches_search_scope('United States (Remote)', config.locations[1], config)
    assert matches_target_location('Brasil (Remoto)', config)
    assert not matches_target_location('Curitiba, PR (Presencial)', config)


def test_resume_variant_selection_and_missing_file(tmp_path):
    coordinator = tmp_path / 'coordinator.pdf'
    manager = tmp_path / 'manager.pdf'
    coordinator.write_bytes(b'coordinator')
    manager.write_bytes(b'manager')
    settings = Settings(role_resume_paths={
        'coordenador': str(coordinator), 'gerente': str(manager),
    })
    assert settings.resume_for_role('COORDENADOR de TI') == coordinator
    assert settings.resume_for_role('Gerente de TI') == manager
    assert settings.resume_for_role('Analista') is None
    coordinator.unlink()
    with pytest.raises(FileNotFoundError):
        settings.resume_for_role('Coordenador de TI')
