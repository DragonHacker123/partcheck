#!/usr/bin/env bash
# Installs the wheel in dist/ as a user would, away from the source, and tries it.
# Needs no solver: the test jobs cover those.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
wheel=$(ls "$root"/dist/partcheck-*.whl)
folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
cp "$root/examples/bracket.step" "$folder"
cd "$folder"

python -m venv plain
plain/bin/pip install --quiet "$wheel"
plain/bin/partcheck --version
plain/bin/partcheck inspect bracket.step >faces.txt
grep -F "volume 11086 mm3" faces.txt
if plain/bin/partcheck mcp 2>error.txt </dev/null; then
  echo "partcheck mcp should need the extra" >&2
  exit 1
fi
grep -F "partcheck[mcp]" error.txt

python -m venv full
full/bin/pip install --quiet "${wheel}[mcp]"
full/bin/python -P - <<'PYTHON'
import anyio
from mcp import Client, StdioServerParameters


async def main():
    async with Client(StdioServerParameters(command="full/bin/partcheck", args=["mcp"])) as client:
        assert len((await client.list_tools()).tools) == 5
        result = await client.call_tool("inspect_part", {"part": "bracket.step"})
        assert result.structured_content["face_count"] == 10, result
    print("the MCP server works")


anyio.run(main)
PYTHON
