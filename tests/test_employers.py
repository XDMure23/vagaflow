import pytest

from agent.discovery.employers import load_registry


def test_registry_accepts_verified_board_shape(tmp_path):
    path = tmp_path / "employers.yaml"
    path.write_text("greenhouse:\n  exemplo: Empresa Exemplo\n", encoding="utf-8")
    assert load_registry(path) == {"greenhouse": {"exemplo": "Empresa Exemplo"}}


def test_registry_rejects_traversal(tmp_path):
    path = tmp_path / "employers.yaml"
    path.write_text("greenhouse:\n  ../secrets: Empresa\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_registry(path)
