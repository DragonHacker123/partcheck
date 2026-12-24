"""Copy the built-in materials into the schema and the docs. Run it after adding one.

python scripts/sync_materials.py
"""

import json
import re
from pathlib import Path

from partcheck import BUILTIN_MATERIALS

ROOT = Path(__file__).parent.parent
SCHEMA = ROOT / "src" / "partcheck" / "partcheck-v1.schema.json"
DOCS = ROOT / "docs" / "check-files.md"


def schema(text: str) -> str:
    data = json.loads(text)
    data["properties"]["material"]["anyOf"][0]["enum"] = list(BUILTIN_MATERIALS)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def docs(text: str) -> str:
    def spaced(value: float) -> str:
        return f"{value:,.10g}".replace(",", " ")

    rows = [
        f"| `{m.name}` | {spaced(m.yield_strength_mpa)} | {spaced(m.youngs_modulus_mpa)} | {m.source} |\n"
        for m in BUILTIN_MATERIALS.values()
    ]
    table = r"(\| Name \| Yield, MPa .*\n\|[-|]+\n)(?:\|.*\n)+"
    changed, count = re.subn(table, lambda match: match[1] + "".join(rows), text)
    assert count == 1, "docs/check-files.md must have one table of materials"
    return changed


def main() -> None:
    for path, update in ((SCHEMA, schema), (DOCS, docs)):
        old = path.read_text(encoding="utf-8")
        new = update(old)
        if new != old:
            path.write_text(new, encoding="utf-8", newline="\n")
            print(f"updated {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
