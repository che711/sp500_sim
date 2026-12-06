from sp500_sim.runner import PACKAGE_DIR, git_commit


def test_git_commit_does_not_depend_on_current_dir(tmp_path, monkeypatch):
    expected = git_commit(PACKAGE_DIR)
    monkeypatch.chdir(tmp_path)  # чужая папка, не репозиторий
    assert git_commit() == expected


def test_git_commit_outside_repo_is_none(tmp_path):
    assert git_commit(tmp_path) is None
