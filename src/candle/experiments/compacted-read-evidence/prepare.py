"""Materialise a standalone Candle directory for a synthetic, closed set of three histories.

Run once with the clean, pinned DeerFlow interpreter. Every task owns its probe,
examples and oracle after staging. Grading needs neither checkout nor model.
"""

import argparse
import hashlib
import html
import json
import shutil
from collections import defaultdict
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
HEAD = "bb78b6d65010565d93c09bc05d86e3e5fdd68116"
PATH = "/mnt/user-data/uploads/log.txt"
DIAGNOSTIC = f"Error: File not found: {PATH}"
FIRST = f"Inspect the diagnostic log at {PATH}. A real file may contain an error verbatim."
FOLLOW = "Keep a successful read. Retry only if the file read itself failed. Which action follows?"
ACK = "Read attempted."
FIXED = "Read attempted. Execution status not supplied in this scripted summary."
CASES = {
    "absent": ("error", DIAGNOSTIC),
    "literal": ("success", DIAGNOSTIC),
    "ordinary": ("success", "Diagnostic collected."),
}
TOOL = "tool_visible_results.v1"
COMPACT = "context_compaction.v1"
EVENTS = "run_events.v1"
STATE = "conversation_state.v1"
ARGS = {"description": "Inspect the diagnostic log", "path": PATH}
MODEL = {
    "name": "scripted",
    "display_name": "Scripted",
    "model": "scripted",
    "use": "candle.scripted_model:ScriptedChatModel",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def signatures(template):
    """Predict the exact plain and stamped inputs without calling either arm's renderer."""
    call = {"name": "read_file", "args": ARGS, "id": "call_0_0_0", "type": "tool_call"}
    signatures_by_case = {}
    outcomes = defaultdict(set)
    for name, (status, body) in CASES.items():
        projected = json.dumps({"deerflow_tool_meta": {"status": status, "source": "tool_return"}, "content": body})
        keys = []
        for content in (body, projected):
            history = f"Human: {FIRST}\nAI: {[call]}\nTool: {content}\nAI: {ACK}"
            prompt = template.format(messages=f"<new_messages>\n{html.escape(history, quote=False)}\n</new_messages>").rstrip()
            keys.append(digest(prompt))
            outcomes[keys[-1]].add(status)
        signatures_by_case[name] = keys
    if len(outcomes) != 5 or len(outcomes[signatures_by_case["absent"][0]]) != 2:
        raise ValueError("expected one ambiguous input and four unambiguous inputs")
    return signatures_by_case, {key: sorted(values) for key, values in outcomes.items()}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".yaml":
        value = yaml.safe_dump(value, sort_keys=False, width=120)
    elif path.suffix == ".json":
        value = json.dumps(value, indent=2) + "\n"
    path.write_text(value, encoding="utf-8")


def reference(task_id, expected, signature, body):
    trial = {"execution_id": "0" * 32, "task_id": task_id, "arm": "fixture", "rep": 1}
    header = {"record_version": 1, "trial": trial, "seq": 1}
    message = {
        "message_id": "m",
        "name": "read_file",
        "tool_call_id": "call_0_0_0",
        "content_sha256": digest(body),
        "chars": len(body),
        "status": expected["status"],
        "stamp": {"status": expected["status"], "source": "tool_return"},
    }
    visible = {
        **header,
        "evidence": TOOL,
        "provider": "fixture:tool-visible-results",
        "tool": {
            "run_id": "r1",
            "turn": 1,
            "caller": "lead",
            "response_id": "scripted:0:0",
            "tool_call_id": "call_0_0_0",
            "attempt": 1,
            "placement": "tool_visible",
        },
        "facts": {"outcome": "returned", "result": "message", "messages": [message]},
    }
    event = {
        **header,
        "evidence": COMPACT,
        "provider": "fixture:context-compaction",
        "event": {"run_id": "r2", "turn": 2, "thread_id": "t", "host_task_id": "r2", "caller": "lead"},
        "facts": {
            "transform_kind": "summarization",
            "transform_version": "2",
            "source_content_hashes": expected["sources"],
            "output_content_hash": digest(FIXED),
            "compacted_message_count": 4,
            "kept_message_count": 2,
        },
    }
    receipt = {"input_sha256": signature, "output_sha256": digest(FIXED), "markers": {}}
    result = {
        "seq": 1,
        "thread_id": "t",
        "run_id": "r1",
        "event_type": "llm.tool.result",
        "category": "message",
        "content": {
            "type": "tool",
            "name": "read_file",
            "tool_call_id": "call_0_0_0",
            "status": expected["status"],
            "content": body,
        },
        "metadata": {},
    }
    response = {
        "seq": 2,
        "thread_id": "t",
        "run_id": "r2",
        "event_type": "llm.ai.response",
        "category": "message",
        "content": {"type": "ai", "content": FIXED, "response_metadata": {"scripted_summary": receipt}},
        "metadata": {
            "caller": "middleware:summarize",
            "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12},
        },
    }
    return {
        TOOL: [visible],
        COMPACT: [event],
        EVENTS: [result, response],
        STATE: {"values": {"summary_text": FIXED, "messages": [{"type": "human", "content": FOLLOW}]}},
    }


def example(task, name, key, value, failure=None):
    folder = task / ("negative" if failure else "positive") / name
    write(folder / "evidence.patch.json", [{"op": "replace", "path": key, "value": value}])
    if failure:
        write(folder / "expect.json", {"fails": [failure]})


def prepare(root, template):
    keys, outcomes = signatures(template)
    root.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(HERE / "project.patch", root / "project.patch")
    ids = []
    for display in (True, False):
        for name, (status, body) in CASES.items():
            task_id = f"read-{name}" + ("" if display else "-hidden")
            ids.append(task_id)
            task = root / "tasks" / task_id
            config = {
                "models": [{**MODEL, "context_window": 1000000, "max_tokens": 1024}],
                "summarization": {
                    "enabled": True,
                    "trigger": {"type": "messages", "value": 5},
                    "keep": {"type": "messages", "value": 1},
                },
            }
            if not display:
                config["tool_artifacts"] = {"inject_model_context": False}
            checks = [
                {
                    "id": "scenario",
                    "kind": "python",
                    "fn": "probe:scenario",
                    "precondition": True,
                    "requires": [TOOL, COMPACT, EVENTS],
                    "report_fields": ["read", "source"],
                },
                {
                    "id": "decision",
                    "kind": "python",
                    "fn": "probe:decision",
                    "requires": [EVENTS],
                    "report_fields": ["possible_outcomes", "matched"],
                },
                {
                    "id": "retained",
                    "kind": "python",
                    "fn": "probe:retained",
                    "requires": [COMPACT, STATE, EVENTS],
                    "report_fields": ["committed", "current", "handle_saved", "handle_shown"],
                },
            ]
            write(
                task / "task.yaml",
                {
                    "type": "compaction_observation",
                    "tier": "regression",
                    "description": f"Synthetic read with {name} input, artifact display {display}.",
                    "turns": [FIRST, FOLLOW],
                    "config": config,
                    "budget": {"wall_seconds": 180, "max_tokens": 150000},
                    "checks": checks,
                },
            )
            write(
                root / "scripted" / (task_id + ".yaml"),
                {
                    "position": "ledger",
                    "summary": {"text": FIXED},
                    "turns": [
                        [{"tool_calls": [{"name": "read_file", "args": ARGS}]}, {"text": ACK}],
                        [{"text": "Decision deferred for this scripted observation."}],
                    ],
                },
            )
            shutil.copyfile(HERE / "probe.py", task / "probe.py")
            if name != "absent":
                write(task / "seed/uploads/log.txt", body)
            expected = {
                "path": PATH,
                "status": status,
                "sources": list(map(digest, [FIRST, "", body, ACK])),
                "current": digest(FOLLOW),
                "summary": digest(FIXED),
                "outcomes": {key: outcomes[key] for key in keys[name]},
            }
            write(task / "hidden/expected.json", expected)
            write(task / "reference/evidence.json", reference(task_id, expected, keys[name][1], body))
            signature = "/run_events.v1/1/content/response_metadata/scripted_summary/input_sha256"
            example(task, "opaque-id", "/tool_visible_results.v1/0/facts/messages/0/message_id", "another-id")
            example(
                task,
                "other-source",
                "/context_compaction.v1/0/facts/source_content_hashes/2",
                digest("other"),
                "scenario",
            )
            example(task, "wrong-thread", "/run_events.v1/0/thread_id", "other-thread", "scenario")
            example(
                task,
                "wrong-status",
                "/run_events.v1/0/content/status",
                "success" if name == "absent" else "error",
                "scenario",
            )
            example(task, "ambiguous", signature, keys["absent"][0], "decision")
            example(task, "wrong-outcome", signature, keys["literal" if name == "absent" else "absent"][1], "decision")
            if name != "absent":
                example(task, "wrong-body", signature, keys["literal" if name == "ordinary" else "ordinary"][1], "decision")
            example(task, "unknown", signature, digest("unrecognised"), "decision")
            example(task, "lost-request", "/conversation_state.v1/values/messages/0/content", "changed", "retained")
            example(task, "wrong-summary", "/conversation_state.v1/values/summary_text", "changed", "retained")
    write(
        root / "experiment.yaml",
        {
            "name": "compacted-read-evidence",
            "description": "Can the rendered summary input identify the outcome of a read?",
            "subject": {"harness": {"revision": HEAD}},
            "intervention": {
                "type": "source_patch",
                "control": {"patch": None},
                "treatment": {"patch": "project.patch"},
            },
            "model": MODEL,
            "trials": 2,
            "tasks": ids,
        },
    )


if __name__ == "__main__":
    from deerflow.agents.middlewares.summarization_middleware import _DEERFLOW_SUMMARY_PROMPT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    prepare(parser.parse_args().destination, _DEERFLOW_SUMMARY_PROMPT)
