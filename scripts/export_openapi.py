import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.openapi import build_api_openapi, build_v1_openapi
from main import app


def main() -> None:
    parser = argparse.ArgumentParser(description="Export OpenAPI 3.1 YAML from the FastAPI routes.")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs")
    parser.add_argument("--only", choices=("all", "v1", "api"), default="all")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for domain, build in (("v1", build_v1_openapi), ("api", build_api_openapi)):
        if args.only in ("all", domain):
            path = args.output_dir / f"openapi-{domain}.yaml"
            content = yaml.safe_dump(build(app), sort_keys=False, allow_unicode=True)
            path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
