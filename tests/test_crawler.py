from unittest.mock import Mock

import pytest

from icon_manager.config.user import UserConfig
from icon_manager.crawler.crawler import (
    async_crawling_folders,
    crawling_folders,
)
from icon_manager.interfaces.path import Folder, IconSearchFolder


@pytest.fixture
def search_root(tmp_path):
    (tmp_path / "top.txt").write_text("top")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "nested.ico").write_text("nested")
    return tmp_path


@pytest.fixture
def user_config():
    config = Mock(spec=UserConfig)
    config.name = "test-config"
    return config


def file_names(folder: Folder) -> list[str]:
    return sorted(file.name for file in folder.files)


class TestCrawlingFolders:
    def test_crawling_yields_files_of_root(self, search_root):
        folders = crawling_folders([IconSearchFolder(str(search_root), None)])

        assert len(folders) == 1
        assert file_names(folders[0]) == ["top.txt"]

    def test_crawling_yields_files_of_sub_folder(self, search_root):
        folders = crawling_folders([IconSearchFolder(str(search_root), None)])

        sub_folders = folders[0].folders
        assert len(sub_folders) == 1
        assert sub_folders[0].name == "sub"
        assert file_names(sub_folders[0]) == ["nested.ico"]

    def test_crawling_sets_parent_of_crawled_file(self, search_root):
        folders = crawling_folders([IconSearchFolder(str(search_root), None)])

        root = folders[0]
        assert root.files[0].parent is root
        assert root.files[0].excluded is False


class TestAsyncCrawlingFolders:
    def test_async_crawling_yields_files_of_root(self, user_config, search_root):
        folders = async_crawling_folders(user_config, [IconSearchFolder(str(search_root), None)])

        assert len(folders) == 1
        assert file_names(folders[0]) == ["top.txt"]

    def test_async_crawling_yields_files_of_sub_folder(self, user_config, search_root):
        folders = async_crawling_folders(user_config, [IconSearchFolder(str(search_root), None)])

        sub_folders = folders[0].folders
        assert len(sub_folders) == 1
        assert file_names(sub_folders[0]) == ["nested.ico"]


class TestCrawlingFailuresAreLogged:
    def test_failing_task_is_logged_as_error(self, user_config, search_root, monkeypatch, caplog):
        def fail(*args, **kwargs):
            raise OSError("scandir denied")

        monkeypatch.setattr("icon_manager.crawler.crawler._async_crawling", fail)

        with caplog.at_level("ERROR", logger="icon_manager.crawler.crawler"):
            folders = async_crawling_folders(user_config, [IconSearchFolder(str(search_root), None)])

        assert folders == []
        assert any(record.levelname == "ERROR" for record in caplog.records)
        assert "scandir denied" in caplog.text
