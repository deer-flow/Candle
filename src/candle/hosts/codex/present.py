"""The delivery tool lent to an agent that has none: an MCP server over stdio.

``python present.py <data root> <receipts file>``. It uses the standard library
only and appends one line per call to the receipts file before it answers, so a
receipt exists for every delivery the agent was told had happened.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

TOOL = {
    "name": "present_files",
    "description": "Hand finished files to the user. Only files in the deliver directory can be handed over. The user sees no other file.",
    "inputSchema": {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": "string"}, "minItems": 1, "description": "Paths such as deliver/report.md"}}, "required": ["paths"], "additionalProperties": False},
}


def present(root: Path, paths: Any) -> tuple[list[str], str | None]:
    """The logical paths handed over, or why none was."""
    if not isinstance(paths, list) or not paths or not all(isinstance(path, str) for path in paths):
        return [], "paths is a list of file paths"
    found = []
    for path in paths:
        full = (root / path).resolve()
        if not full.is_relative_to((root / "deliver").resolve()) or not full.is_file():
            return [], f"{path} is not a file in the deliver directory"
        found.append(full.relative_to(root.resolve()).as_posix())
    return found, None


def main(root: Path, receipts: Path) -> None:
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        result: dict[str, Any] = {}
        match message.get("method"):
            case "initialize":
                result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}}, "serverInfo": {"name": "candle", "version": "1"}}
            case "tools/list":
                result = {"tools": [TOOL]}
            case "tools/call":
                asked = message["params"].get("arguments", {}).get("paths")
                paths, problem = present(root, asked)
                with receipts.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"asked": asked, "presented": paths, "problem": problem}, ensure_ascii=False) + "\n")
                result = {"content": [{"type": "text", "text": problem or f"Presented to the user: {', '.join(paths)}"}], "isError": problem is not None}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
