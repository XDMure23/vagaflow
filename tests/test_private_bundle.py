import pytest

from agent.private_bundle import export_bundle, import_bundle, scaffold_candidate


def test_encrypted_backup_round_trip_without_browser_credentials(tmp_path):
    root = tmp_path / "source"
    (root / "profile" / "ats").mkdir(parents=True)
    (root / "data" / "resume_repository" / "versions").mkdir(parents=True)
    (root / "profile" / "intake.yaml").write_text("name: Candidate One")
    (root / "profile" / "ats" / "coordenador.tex").write_text("resume")
    (root / "data" / "resume_repository" / "versions" / "manifest.json").write_text("{}")
    (root / "browser_profile").mkdir()
    (root / "browser_profile" / "cookies").write_text("SECRET")
    bundle = tmp_path / "backup.cbackup"
    assert export_bundle(root, bundle, "strong example password") == 3
    assert b"Candidate One" not in bundle.read_bytes()
    with pytest.raises(ValueError, match="Wrong password"):
        import_bundle(bundle, tmp_path / "wrong", "nope")
    target = tmp_path / "restored"
    target.mkdir()
    (target / "pyproject.toml").write_text("[project]")
    assert import_bundle(bundle, target, "strong example password") == 3
    assert (target / "profile" / "intake.yaml").read_text() == "name: Candidate One"
    assert not (target / "browser_profile").exists()
    with pytest.raises(FileExistsError):
        import_bundle(bundle, target, "strong example password")


def test_scaffold_does_not_copy_other_candidate_data(tmp_path):
    project = tmp_path / "project"
    (project / "profile").mkdir(parents=True)
    (project / "profile" / "intake.example.yaml").write_text("name: YOUR_NAME")
    (project / "profile" / "intake.yaml").write_text("name: Example Candidate")
    created = scaffold_candidate(project, tmp_path / "spouse")
    assert created.read_text() == "name: YOUR_NAME"
    assert "Example Candidate" not in created.read_text()
