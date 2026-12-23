"""Refresh the bundled OpenAPI document from an sf-pdf-api checkout.

    uv run python scripts/sync_openapi.py ~/Code/sf-pdf-api           # write
    uv run python scripts/sync_openapi.py ~/Code/sf-pdf-api --check   # only compare; exit 1 on a difference

The API's own exporter runs in the API's own environment, so the document passes the API's release gate and never
contains the admin routes.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BUNDLED = Path(__file__).resolve().parents[1] / "src/sf_ayepdf_mcp/openapi.json"


def export(checkout: Path) -> str:
    """The public document of the API in `checkout`."""
    # The API must not import packages of the environment this script runs in.
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "openapi.json"
        command = ["uv", "run", "--locked", "python", "scripts/export-openapi.py", "--out", str(out)]
        subprocess.run(command, cwd=checkout, env=env, check=True)  # noqa: S603 - fixed command, no shell
        return out.read_text(encoding="utf-8")


def main() -> int:
    """Write the document, or compare it with `--check`."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checkout", type=Path, help="path of the sf-pdf-api checkout")
    parser.add_argument("--check", action="store_true", help="compare only")
    args = parser.parse_args()
    document = export(args.checkout)
    if document == BUNDLED.read_text(encoding="utf-8"):
        print("openapi.json is up to date")
        return 0
    if args.check:
        print("openapi.json differs from the API; run scripts/sync_openapi.py without --check", file=sys.stderr)
        return 1
    BUNDLED.write_text(document, encoding="utf-8")
    print("openapi.json updated; run the tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
