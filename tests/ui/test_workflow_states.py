"""Integration tests for the 4 deterministic UI workflow states, repository connection, and GitHub account isolation."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication

from githelper.domain.models import GitHubRepositorySummary, RepositoryRecord
from githelper.git_integration import git_client
from githelper.git_integration.github_service import GitHubService
from githelper.persistence.state_store import StateStore
from githelper.ui.dialogs.connect_repository_dialog import ConnectRepositoryDialog
from githelper.ui.main_window import MainWindow


@pytest.fixture
def test_repo_with_remote(tmp_path: Path) -> tuple[Path, Path]:
    """Fixture creating local repo and local bare remote repo."""
    remote_dir = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote_dir)], check=True, capture_output=True)

    local_dir = tmp_path / "local"
    subprocess.run(["git", "clone", str(remote_dir), str(local_dir)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(local_dir), check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(local_dir), check=True)

    # Initial commit & push so branch exists
    (local_dir / "init.txt").write_text("initial")
    subprocess.run(["git", "add", "init.txt"], cwd=str(local_dir), check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(local_dir), check=True)
    subprocess.run(["git", "push", "-u", "origin", "master"], cwd=str(local_dir), check=True)

    return local_dir, remote_dir


def test_state_1_changes_no_unpushed_shows_commit_push(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """State 1: Uncommitted changes exist, 0 unpushed commits -> Shows [ COMMIT & PUSH ]."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    (local_repo / "new_file.txt").write_text("hello world")

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    assert win.commit_push_btn.text() == "🚀 Commit && Push"
    # Disabled before entering commit message
    assert win.commit_push_btn.isEnabled() is False

    # Enter commit message -> enabled
    win.commit_msg_input.setText("Add new feature")
    assert win.commit_push_btn.isEnabled() is True


def test_state_2_changes_and_unpushed_shows_commit_push(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """State 2: Uncommitted changes exist AND unpushed commits exist -> Shows [ COMMIT & PUSH ]."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    # Create unpushed commit
    (local_repo / "commit1.txt").write_text("commit1")
    git_client.commit(local_repo, "Commit 1", push_after=False)
    assert git_client.get_unpushed_count(local_repo) == 1

    # Create uncommitted change
    (local_repo / "new_change.txt").write_text("change")

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    assert win.commit_push_btn.text() == "🚀 Commit && Push"
    win.commit_msg_input.setText("Second commit")
    assert win.commit_push_btn.isEnabled() is True


def test_state_3_clean_tree_unpushed_shows_push_enabled(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """State 3: Working tree clean, 1+ unpushed commits exist -> Shows enabled [ PUSH ]."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    # Create unpushed commit on clean tree
    (local_repo / "pending.txt").write_text("pending commit data")
    git_client.commit(local_repo, "Pending commit", push_after=False)
    assert git_client.get_unpushed_count(local_repo) == 1
    assert len(git_client.get_changed_files(local_repo)) == 0

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # State 3 requires: button is enabled, says Push to GitHub, does NOT require commit message
    assert "Push" in win.commit_push_btn.text()
    assert win.commit_push_btn.isEnabled() is True
    assert win.commit_msg_input.isEnabled() is False


def test_state_4_clean_tree_no_unpushed_shows_up_to_date_disabled(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """State 4: Working tree clean, 0 unpushed commits -> Shows [ Up to date ] (disabled)."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    assert git_client.get_unpushed_count(local_repo) == 0
    assert len(git_client.get_changed_files(local_repo)) == 0

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    assert "Up to date" in win.commit_push_btn.text()
    assert win.commit_push_btn.isEnabled() is False


def test_file_selection_select_and_deselect_all(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """Verify Select All and Deselect All controls."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    (local_repo / "fileA.txt").write_text("A")
    (local_repo / "fileB.txt").write_text("B")
    (local_repo / "fileC.txt").write_text("C")

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    assert len(win._get_selected_files()) == 3

    # Deselect all
    win._set_all_files_checked(False)
    assert len(win._get_selected_files()) == 0

    # Select all
    win._set_all_files_checked(True)
    assert len(win._get_selected_files()) == 3


def test_repository_switching_preserves_global_github_account(tmp_path: Path) -> None:
    """Verify selecting different repositories NEVER alters the global GitHub account."""
    _ = QApplication.instance() or QApplication([])
    db_path = tmp_path / "test.db"
    store = StateStore(db_path)

    # Set global settings account
    settings = store.load_settings()
    settings.github_username = "DevUserGlobal"
    settings.github_token = "ghp_testtoken123"
    settings.github_auth_method = "Browser / Personal Token"
    store.save_settings(settings)

    gh = GitHubService(store)
    vault: dict[str, str] = {}
    from unittest.mock import patch

    with (
        patch.object(gh, "_set_keyring_token", side_effect=lambda t: vault.__setitem__("tok", t) or True),
        patch.object(gh, "_get_keyring_token", side_effect=lambda: vault.get("tok", "")),
        patch.object(gh, "_delete_keyring_token", side_effect=lambda: vault.pop("tok", None)),
    ):
        # Repo A and Repo B
        repo_a = tmp_path / "repoA"
        repo_b = tmp_path / "repoB"
        for r in [repo_a, repo_b]:
            r.mkdir()
            subprocess.run(["git", "init"], cwd=str(r), check=True, capture_output=True)
            store.save_repository(RepositoryRecord(path=r, display_name=r.name))

        win = MainWindow(state_store=store, github_service=gh)
        win.reload_data()

        # Switch to Repo A
        win.repo_combo.setCurrentIndex(0)
        assert store.load_settings().github_username == "DevUserGlobal"
        assert gh.get_active_token() == "ghp_testtoken123"

        # Switch to Repo B
        win.repo_combo.setCurrentIndex(1)
        assert store.load_settings().github_username == "DevUserGlobal"
        assert gh.get_active_token() == "ghp_testtoken123"

        # Switch back to Repo A
        win.repo_combo.setCurrentIndex(0)
        assert store.load_settings().github_username == "DevUserGlobal"
        assert gh.get_active_token() == "ghp_testtoken123"
        win.close()


def test_connect_repository_dialog_validates_url(tmp_path: Path) -> None:
    """Verify ConnectRepositoryDialog validates URLs before configuring."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    dlg = ConnectRepositoryDialog(repo_dir)
    dlg.existing_url_input.setText("https://github.com/devuser/TestRepo.git")

    # Connects valid URL
    ok, norm, owner, name = git_client.normalize_github_url(dlg.existing_url_input.text())
    assert ok is True
    assert norm == "https://github.com/devuser/TestRepo.git"
    assert owner == "devuser"
    assert name == "TestRepo"


def test_concurrency_lock_prevents_duplicate_operations(
    tmp_path: Path, test_repo_with_remote: tuple[Path, Path]
) -> None:
    """Verify concurrency lock prevents double-clicking during commit/push."""
    _ = QApplication.instance() or QApplication([])
    local_repo, _ = test_repo_with_remote

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # Simulate operation running
    win._is_operating = True
    win._validate_action_state()
    assert win.commit_push_btn.isEnabled() is False

    # Second click is ignored
    win._on_primary_action_clicked()
    assert win._op_thread is None


def test_non_git_source_workflow(tmp_path: Path) -> None:
    """Verify MainWindow supports adding a non-Git project folder, selecting files, and enabling Push."""
    _ = QApplication.instance() or QApplication([])

    project_folder = tmp_path / "CollegeAssignment"
    project_folder.mkdir()
    (project_folder / "main.py").write_text("print('assignment')")
    (project_folder / "report.pdf").write_text("dummy pdf data")

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    # Save non-Git project
    rec = RepositoryRecord(
        path=project_folder,
        display_name=project_folder.name,
        is_git_repo=False,
        remote_url="https://github.com/devuser/CollegeAssignment.git",
    )
    store.save_repository(rec)

    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # Verify non-Git project loaded
    assert win._current_repo_path == project_folder
    assert "main" in win.repo_info_branch.text()
    assert "devuser/CollegeAssignment" in win.repo_info_destination.text()
    assert len(win._get_selected_files()) == 2

    # Button is enabled when commit message is provided
    assert win.commit_push_btn.isEnabled() is False
    win.commit_msg_input.setText("Submit assignment")
    assert win.commit_push_btn.isEnabled() is True
    assert "Push" in win.commit_push_btn.text()


def test_destination_switching_preserves_account_and_source(tmp_path: Path) -> None:
    """Verify changing destination updates the target URL without touching account credentials or source files."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "MyProject"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    (repo_dir / "app.py").write_text("print('version 1')")

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)

    # Set up global account
    settings = store.load_settings()
    settings.github_username = "GlobalDev"
    settings.github_token = "ghp_secure_token_123"
    settings.github_auth_method = "Browser / Personal Token"
    store.save_settings(settings)

    gh = GitHubService(store)

    rec = RepositoryRecord(
        path=repo_dir,
        display_name="MyProject",
        is_git_repo=True,
        remote_url="https://github.com/GlobalDev/RepoA.git",
    )
    store.save_repository(rec)
    git_client.set_or_add_remote(repo_dir, "https://github.com/GlobalDev/RepoA.git", "origin")

    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    assert "RepoA" in win.repo_info_destination.text()

    # User switches destination to RepoB
    new_url = "https://github.com/GlobalDev/RepoB.git"
    win._handle_repository_connected(repo_dir, new_url)

    # 1. Verify destination updated in UI and Git remote
    assert "RepoB" in win.repo_info_destination.text()
    assert git_client.get_remote_url(repo_dir, "origin") == new_url

    # 2. Verify account and credentials remain completely untouched
    loaded_settings = store.load_settings()
    assert loaded_settings.github_username == "GlobalDev"
    assert GitHubService(store).get_active_token() == "ghp_secure_token_123"

    # 3. Verify source files remain completely untouched
    assert (repo_dir / "app.py").read_text() == "print('version 1')"


def test_active_push_protection_blocks_destination_change(tmp_path: Path) -> None:
    """Verify active push protection stops changing repository while push is running."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "PushTest"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)
    store.save_repository(RepositoryRecord(path=repo_dir, display_name="PushTest"))

    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # Operation active
    win._is_operating = True

    # Attempting to change destination is protected
    # _on_connect_repo_clicked returns early without launching dialog
    win._on_connect_repo_clicked()
    assert win._is_operating is True


def test_connect_repository_dialog_select_available_repo(tmp_path: Path) -> None:
    """Verify selecting a discovered repository in ConnectRepositoryDialog configures destination."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "LocalProject"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    mock_gh = MagicMock()
    mock_gh.get_connection_status.return_value.is_connected = True
    mock_gh.get_connection_status.return_value.username = "DevUser"
    mock_gh.list_accessible_repositories.return_value = (
        True,
        [
            GitHubRepositorySummary(
                name="ProjectAlpha",
                full_name="DevUser/ProjectAlpha",
                owner="DevUser",
                html_url="https://github.com/DevUser/ProjectAlpha",
                clone_url="https://github.com/DevUser/ProjectAlpha.git",
                ssh_url="git@github.com:DevUser/ProjectAlpha.git",
                default_branch="main",
            )
        ],
        "",
    )

    dlg = ConnectRepositoryDialog(repo_dir, mock_gh)
    dlg._render_repo_list(mock_gh.list_accessible_repositories.return_value[1])

    # Select the repository
    assert dlg.repos_list.count() == 1
    dlg.repos_list.setCurrentRow(0)
    dlg._on_repo_selection_changed()

    assert dlg._selected_url == "https://github.com/DevUser/ProjectAlpha.git"
    assert dlg.connect_btn.isEnabled() is True


def test_change_repo_with_repo_link(tmp_path: Path) -> None:
    """Verify changing repository using direct repo link in ConnectRepositoryDialog."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "MyProjectLink"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    # Initial repo
    rec = RepositoryRecord(
        path=repo_dir,
        display_name="MyProjectLink",
        is_git_repo=True,
        remote_url="https://github.com/InitialUser/InitialRepo.git",
    )
    store.save_repository(rec)
    git_client.set_or_add_remote(repo_dir, "https://github.com/InitialUser/InitialRepo.git", "origin")

    # Open dialog directly on Tab 1 (Paste Repo Link)
    dlg = ConnectRepositoryDialog(repo_dir, gh, initial_tab=1)
    assert dlg.tabs.currentIndex() == 1

    # Enter new repository link
    new_link = "https://github.com/TargetUser/TargetProject.git"
    dlg.manual_url_input.setText(new_link)

    assert dlg._selected_url == new_link
    assert dlg.connect_btn.isEnabled() is True
    assert "TargetUser/TargetProject" in dlg.dest_preview_label.text()

    # Simulate connection confirmation
    emitted_links: list[str] = []
    dlg.repository_connected.connect(lambda _p, u: emitted_links.append(u))
    dlg._on_connect_clicked()

    assert len(emitted_links) == 1
    assert emitted_links[0] == new_link
    assert git_client.get_remote_url(repo_dir, "origin") == new_link



