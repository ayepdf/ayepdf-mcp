"""Start-up configuration: defaults, aliases and refusals."""

import os

import pytest

from sf_ayepdf_mcp.config import DEFAULT_API_URL, DEFAULT_TIMEOUT_S, ConfigError, Settings


def load(**env):
    return Settings.from_env({"AYEPDF_API_KEY": "k"} | env)


def test_defaults_are_production_url_and_no_local_access():
    settings = load()
    assert (settings.api_url, settings.timeout_s) == (DEFAULT_API_URL, DEFAULT_TIMEOUT_S)
    assert settings.file_roots == ()
    assert settings.allow_delete is False


def test_reads_the_process_environment_by_default(clean_env):
    clean_env.setenv("AYEPDF_API_KEY", "from-process")
    assert Settings.from_env().api_key == "from-process"


def test_all_options(tmp_path):
    other = tmp_path / "b"
    other.mkdir()
    settings = load(
        AYEPDF_API_URL="https://api.example.com/",
        AYEPDF_FILES_DIR=f"{tmp_path}{os.pathsep} {other} {os.pathsep}",
        AYEPDF_ALLOW_DELETE="Yes",
        AYEPDF_TIMEOUT_S="2.5",
    )
    assert settings.api_url == "https://api.example.com"
    assert settings.file_roots == (tmp_path, other)
    assert settings.allow_delete is True
    assert settings.timeout_s == 2.5


def test_older_variable_names_work():
    settings = Settings.from_env({"SFPDF_API_KEY": "old", "SFPDF_API_URL": "https://old.example.com"})
    assert (settings.api_key, settings.api_url) == ("old", "https://old.example.com")


def test_equal_values_under_both_names_are_fine_but_a_conflict_is_not():
    assert load(SFPDF_API_KEY="k").api_key == "k"
    with pytest.raises(ConfigError, match="different values"):
        load(SFPDF_API_KEY="other")


def test_missing_key():
    with pytest.raises(ConfigError, match="AYEPDF_API_KEY is not set"):
        Settings.from_env({"AYEPDF_API_KEY": "  "})


@pytest.mark.parametrize("key", ["with space", "line\nbreak", "ünicode"])
def test_malformed_key_is_refused_without_echoing_it(key):
    with pytest.raises(ConfigError) as caught:
        load(AYEPDF_API_KEY=key)
    assert key not in str(caught.value)


@pytest.mark.parametrize("key", ["${AYEPDF_API_KEY}", "${env:AYEPDF_API_KEY}", "${input:ayepdf-key}"])
def test_a_placeholder_that_the_application_did_not_fill_in(key):
    with pytest.raises(ConfigError, match="does not fill in variables"):
        load(AYEPDF_API_KEY=key)


def test_key_is_not_in_the_repr():
    assert "very-secret" not in repr(load(AYEPDF_API_KEY="very-secret"))


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000"])
def test_plain_http_is_allowed_on_loopback(url):
    assert load(AYEPDF_API_URL=url).api_url == url


@pytest.mark.parametrize(
    "url",
    ["http://api.example.com", "ftp://localhost", "https://", "https://u:p@example.com", "https://e.com/?a=1", "x"]
    + ["https://:pw@example.com", "https://example.com:port", "https://[::1"],
)
def test_unsafe_or_malformed_url_is_refused(url):
    with pytest.raises(ConfigError, match="AYEPDF_API_URL"):
        load(AYEPDF_API_URL=url)


def test_file_roots_must_be_existing_absolute_directories(tmp_path):
    file = tmp_path / "f"
    file.touch()
    for bad in ("relative", str(file), str(tmp_path / "missing")):
        with pytest.raises(ConfigError, match="AYEPDF_FILES_DIR"):
            load(AYEPDF_FILES_DIR=bad)


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "soon"])
def test_bad_timeout(value):
    with pytest.raises(ConfigError, match="AYEPDF_TIMEOUT_S"):
        load(AYEPDF_TIMEOUT_S=value)


def test_a_misspelled_flag_does_not_silently_mean_off():
    with pytest.raises(ConfigError, match="AYEPDF_ALLOW_DELETE"):
        load(AYEPDF_ALLOW_DELETE="maybe")
