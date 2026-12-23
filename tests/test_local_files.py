"""The file boundary: what may be read, where it may be written, and which paths are not paths at all."""

import base64
import os
import resource
import signal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from sf_ayepdf_mcp.catalog import Catalog
from sf_ayepdf_mcp.errors import AyePdfError
from sf_ayepdf_mcp.local_files import LocalFiles, inline_local_files

OPERATIONS = Catalog.bundled().operations


def unlimited(size):
    return size


def b64(text):
    return base64.b64encode(text.encode()).decode()


def test_read_relative_absolute_and_from_a_second_root(root, tmp_path):
    second = tmp_path / "second"
    second.mkdir()
    (root / "a.pdf").write_text("A")
    (second / "b.pdf").write_text("B")
    files = LocalFiles((root, second))
    assert files.read("a.pdf", unlimited) == ("a.pdf", b"A")
    assert files.read(str(second / "b.pdf"), unlimited) == ("b.pdf", b"B")


def test_everything_is_refused_without_roots(root):
    with pytest.raises(AyePdfError, match="switched off"):
        LocalFiles(()).read(str(root), unlimited)


@pytest.mark.parametrize("path", ["../secret", "/etc/passwd", "link", "a/../../secret", "dirlink/secret"])
def test_escapes_are_refused_for_reading_and_writing(root, tmp_path, path):
    (tmp_path / "secret").write_text("s")
    (root / "link").symlink_to(tmp_path / "secret")
    (root / "dirlink").symlink_to(tmp_path)
    files = LocalFiles((root,))
    with pytest.raises(AyePdfError, match="outside"):
        files.read(path, unlimited)
    with pytest.raises(AyePdfError, match="outside"):
        files.reserve(path)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=300)
@given(
    parts=st.lists(st.sampled_from(["..", ".", "a", "/", "~", "//", "link", " ", "\\", "é"]), min_size=1, max_size=8)
)
def test_no_combination_of_segments_leaves_the_root(root, tmp_path, parts):
    link = root / "link"
    if not link.is_symlink():
        link.symlink_to(tmp_path)
    try:
        target = LocalFiles((root,)).reserve("/".join(parts))
    except AyePdfError:
        return
    assert target.resolve().is_relative_to(root)


@pytest.mark.parametrize("path", ["", None, 3, "a\0b"])
def test_a_path_must_be_a_usable_string(root, path):
    with pytest.raises(AyePdfError, match="non-empty string"):
        LocalFiles((root,)).read(path, unlimited)


def test_missing_files_directories_and_pipes_are_refused(root):
    os.mkfifo(root / "pipe")  # opening it would block for ever
    for path in ("missing", ".", "pipe"):
        with pytest.raises(AyePdfError, match="not a regular file"):
            LocalFiles((root,)).read(path, unlimited)


def test_size_is_checked_before_reading(root):
    (root / "big").write_text("12345")
    with pytest.raises(AyePdfError, match="5 bytes; the limit of your plan is 4"):
        LocalFiles((root,)).read("big", lambda size: 4)


def test_unreadable_file(root, monkeypatch):
    (root / "a").write_text("x")

    def denied(self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("pathlib.Path.read_bytes", denied)
    with pytest.raises(AyePdfError, match="could not be used: Permission denied"):
        LocalFiles((root,)).read("a", unlimited)


def test_write_never_overwrites(root):
    files = LocalFiles((root,))
    target = files.reserve("new.pdf")
    files.write(target, b"first")
    with pytest.raises(AyePdfError, match="already exists"):
        files.reserve("new.pdf")
    with pytest.raises(AyePdfError, match="could not be used"):  # it appeared after reserve()
        files.write(target, b"second")
    assert target.read_bytes() == b"first"


def test_reserve_needs_an_existing_directory(root):
    with pytest.raises(AyePdfError, match="directory"):
        LocalFiles((root,)).reserve("missing/new.pdf")


def inline(operation, params):
    return inline_local_files(params, OPERATIONS[operation].params, lambda path: (path, path.encode()))


def test_sources_attachments_and_images_are_inlined():
    assert inline("pdf.merge", {"sources": [{"path": "a", "password": "p"}, {"url": "https://x"}]}) == {
        "sources": [{"filename": "a", "password": "p", "base64": b64("a")}, {"url": "https://x"}]
    }
    assert inline("pdf.attachments", {"source": {"file_id": "f"}, "set": [{"path": "b", "filename": "n.csv"}]}) == {
        "source": {"file_id": "f"},
        "set": [{"filename": "n.csv", "base64": b64("b")}],
    }
    assert inline("pdf.watermark", {"source": {"path": "a"}, "image": {"path": "i"}})["image"] == b64("i")
    assert inline("files.upload", {"path": "a"}) == {"filename": "a", "base64": b64("a")}
    assert inline("convert.html-to-pdf", {"source": {"path": "p"}})["source"]["base64"] == b64("p")  # nullable source


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("forms.fill", {"source": {"file_id": "f"}, "values": {"path": "/etc/passwd"}}),
        (
            "ai.extract",
            {"source": {"file_id": "f"}, "schema": {"type": "object", "properties": {"path": {"path": "x"}}}},
        ),
        ("pdf.merge", {"path": "x", "unknown": [{"path": "x"}]}),
        ("pdf.watermark", {"text": {"path": "x"}}),
    ],
)
def test_a_path_that_is_ordinary_data_is_left_alone(operation, params):
    assert inline(operation, params) == params


def test_a_failed_write_leaves_nothing_behind(root):
    """Otherwise a full disk leaves a broken PDF that looks like a result and blocks its own name."""
    files = LocalFiles((root,))
    target = files.reserve("new.pdf")
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, hard))
    try:
        with pytest.raises(AyePdfError, match="could not be used"):
            files.write(target, b"x" * 5000)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, previous)
    assert not target.exists()


def test_paths_the_system_cannot_handle_are_refused_with_a_reason(root):
    """Python 3.11 raises for these, where later versions say that the file does not exist."""
    (root / "loop").symlink_to(root / "loop")
    files = LocalFiles((root,))
    for path in ("x" * 300, "loop"):
        with pytest.raises(AyePdfError):
            files.read(path, unlimited)
    with pytest.raises(AyePdfError):
        files.reserve("x" * 300 + "/a")
