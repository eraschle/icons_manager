import os

from icon_manager.interfaces.path import File, Folder


class TestFileFromPath:
    def test_from_path_without_parent_builds_file(self):
        file = File.from_path("/test/path/picture.png", None)

        assert isinstance(file, File)
        assert file.path == "/test/path/picture.png"
        assert file.name == "picture.png"
        assert file.name_wo_ext == "picture"
        assert file.ext == "png"
        assert file.parent is None
        assert file.excluded is False

    def test_from_path_with_parent_keeps_parent(self):
        parent = Folder.from_path("/test/path", None)

        file = File.from_path("/test/path/picture.png", parent)

        assert file.parent is parent
        assert file.parent_path == "/test/path"
        assert file.parent_name == "path"
        assert file.excluded is False

    def test_from_path_without_extension(self):
        file = File.from_path("/test/path/README", None)

        assert file.name == "README"
        assert file.name_wo_ext == "README"
        assert file.ext is None

    def test_from_path_for_dot_file_has_no_extension(self):
        file = File.from_path("/test/path/.gitignore", None)

        assert file.name == ".gitignore"
        assert file.name_wo_ext == ".gitignore"
        assert file.ext is None

    def test_from_path_for_existing_file_is_file(self, tmp_path):
        path = tmp_path / "icon.ico"
        path.write_text("content")

        file = File.from_path(str(path), None)

        assert file.exists() is True
        assert file.is_file() is True
        assert file.is_dir() is False


class TestFolderFromPath:
    def test_from_path_builds_empty_folder(self):
        folder = Folder.from_path(f"{os.sep}test{os.sep}path", None)

        assert isinstance(folder, Folder)
        assert folder.name == "path"
        assert folder.parent is None
        assert folder.excluded is False
        assert folder.files == []
        assert folder.folders == []
