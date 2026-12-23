"""The documentation matches the code."""

import re
import runpy
from pathlib import Path

from sf_ayepdf_mcp.catalog import Catalog
from sf_ayepdf_mcp.config import DEFAULT_API_URL, DEFAULT_TIMEOUT_S

REPO = Path(__file__).parents[1]
README = (REPO / "README.md").read_text(encoding="utf-8")


def test_tools_doc_is_up_to_date():
    generated = runpy.run_path(str(REPO / "scripts/generate_tools_doc.py"))["render"]()
    assert (REPO / "docs/TOOLS.md").read_text(encoding="utf-8") == generated


def test_readme_counts_and_defaults():
    catalog = Catalog.bundled(local_files=True)
    assert f"{len(catalog.operations)} operations in {len(catalog.families()) + 1} tools" in README
    assert f"({len(catalog.families()['pdf'])} operations)" in README
    assert f"`{DEFAULT_API_URL}`" in README
    assert f"`{DEFAULT_TIMEOUT_S:g}`" in README


def test_every_setting_is_documented():
    source = (REPO / "src/sf_ayepdf_mcp/config.py").read_text(encoding="utf-8")
    for name in set(re.findall(r"AYEPDF_[A-Z_]*[A-Z]", source)) | {"AYEPDF_API_URL"}:
        assert f"`{name}`" in README, name
