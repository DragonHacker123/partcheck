"""Which files the MCP server may read. A mistake here would leak a user's files."""

import os
import sys
from pathlib import Path

import pytest

from partcheck.allowed import AllowedFolders, NotAllowedError

SECRET = b"secret"


@pytest.fixture
def places(tmp_path):
    """An allowed folder, and one next to it whose name starts the same."""
    inside, outside = tmp_path / "parts", tmp_path / "parts-secret"
    (inside / "sub").mkdir(parents=True)
    outside.mkdir()
    (inside / "a.step").write_bytes(b"allowed")
    (outside / "b.step").write_bytes(SECRET)
    return inside, outside


def read(folder, path, max_bytes=1000):
    return AllowedFolders([folder]).read(path, (".step",), max_bytes).content


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("this Windows account may not make links")


def test_files_inside_are_read(places):
    inside, _ = places
    for path in ("a.step", "./sub/../a.step", inside / "a.step", str(inside / "a.step")):
        assert read(inside, path) == b"allowed"


def test_paths_outside_are_refused_whether_or_not_they_exist(places):
    inside, outside = places
    messages = set()
    for name in ("b.step", "missing.step"):
        for path in (outside / name, Path("..") / outside.name / name, inside / ".." / outside.name / name):
            with pytest.raises(NotAllowedError, match="outside the allowed folders") as refused:
                read(inside, path)
            messages.add(str(refused.value).replace(name, "").replace(str(path).replace(name, ""), ""))
    assert len(messages) == 1  # so nobody can find out which files exist


@pytest.mark.parametrize("path", ["", "  ", "a\0.step", "sub", "a.step/x.step", "missing.step", "a.txt"])
def test_other_bad_paths_are_errors(places, path):
    (places[0] / "a.txt").write_bytes(SECRET)
    with pytest.raises(NotAllowedError):
        read(places[0], path)


def test_links_cannot_lead_outside(places):
    inside, outside = places
    link(inside / "file.step", outside / "b.step")
    link(inside / "folder", outside)
    link(inside / "chain.step", inside / "folder" / "b.step")
    for path in ("file.step", "folder/b.step", "chain.step"):
        with pytest.raises(NotAllowedError, match="outside the allowed folders"):
            read(inside, path)


def test_links_that_stay_inside_work(places):
    inside, _ = places
    link(inside / "again.step", inside / "a.step")
    assert read(inside, "again.step") == b"allowed"


def test_a_link_with_an_allowed_name_cannot_hide_another_kind_of_file(places):
    inside, _ = places
    (inside / "keys.txt").write_bytes(SECRET)
    link(inside / "keys.step", inside / "keys.txt")
    with pytest.raises(NotAllowedError, match="expected a file ending in"):
        read(inside, "keys.step")


def test_a_folder_swapped_for_a_link_after_the_check(places, monkeypatch):
    """The path is checked, then the folder in it is replaced, then the file is opened."""
    inside, outside = places
    (inside / "sub" / "b.step").write_bytes(b"allowed")
    folders = AllowedFolders([inside])
    real_open = os.open

    def swap_first(path, flags, *args, **kwargs):
        monkeypatch.setattr(os, "open", real_open)
        (inside / "sub").rename(inside / "old")
        link(inside / "sub", outside)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_first)
    with pytest.raises(NotAllowedError):
        folders.read("sub/b.step", (".step",), 1000)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no named pipes in folders")
def test_a_named_pipe_is_refused_without_waiting(places):
    os.mkfifo(places[0] / "pipe.step")
    with pytest.raises(NotAllowedError, match="not an ordinary file"):
        read(places[0], "pipe.step")


def test_size_limit(places):
    assert read(places[0], "a.step", max_bytes=7) == b"allowed"
    with pytest.raises(NotAllowedError, match="larger than the limit"):
        read(places[0], "a.step", max_bytes=6)


def test_the_folders_themselves(places, tmp_path):
    inside, outside = places
    with pytest.raises(NotAllowedError, match="no such folder"):
        AllowedFolders([tmp_path / "missing"])
    both = AllowedFolders([inside, outside])
    assert both.read(outside / "b.step", (".step",), 1000).content == SECRET
    link(tmp_path / "alias", inside)
    assert read(tmp_path / "alias", tmp_path / "alias" / "a.step") == b"allowed"
