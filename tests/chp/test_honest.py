"""Hosts that tell the truth in another way. None of it may look like a lie, and none of it may count for more than was compared.

From lab/round4/coupling.md: orders, representations and actors that the first two hosts happened not to use.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from exchange import ANSWER, COMPACT, DEFAULT, SUMMARY, USER, Exchange, make_plan, manifest, message

from candle.chp import dialects as d
from candle.chp import endpoint as e
from candle.chp import evidence, grade, report, rules
from candle.chp import records as r
from candle.chp import schema as s
from candle.chp.view import Missing

WIRE = r.Need(tap="model.wire", level="independent")
REWRITE = r.Need(tap="context.rewrite", level="reconciled")


def compacted(tmp_path, returned="AB", roles=False, who="main", forged=False, counted=None):
    """One answer issues calls A and B. Their results come back in the order ``returned``; then the history is summarized."""
    calls = tuple(("read", {"path": x}) for x in "AB")
    spec = e.Script(((e.Reply(calls=calls), e.Reply(text="both"), e.Reply(text=ANSWER)),), {SUMMARY: e.Reply(text="short")})
    frozen, staged = make_plan(manifest(COMPACT | {"context.budget": ("main",)}), spec, REWRITE)
    case = Exchange(tmp_path, frozen, 0, spec)
    tools = [{"type": "function", "function": {"name": "read", "parameters": {}}}]
    answer, issued = case.ask([USER], tools=tools)
    ids, sources, results = dict(zip("AB", issued.calls, strict=True)), [issued.sha256], []
    for x in returned:
        results.append({"role": "tool", "content": x, "tool_call_id": ids[x].id})
        case.emit("conversation", s.ConversationBody(message=message("tool", x, call_id=ids[x].id, id="msg" + x, name="read")))
        sources.append(d.digest(x))
    reply, last = case.ask([USER, answer, *results], tools=tools)
    sources.append(last.sha256)
    if forged:
        results[0] = results[0] | {"content": "not what the tool said"}
    transcript = [USER, answer, *results, reply]
    _, summary = case.ask(transcript if roles else [{"role": "user", "content": d.canonical(transcript)}], SUMMARY)
    case.emit("context.rewrite", s.RewriteBody(transform="summary", version="1", removed=tuple(sources), kept=1, inserted_sha256=summary.sha256), who)
    case.emit("context.pass", s.PassBody(removed=len(sources), calls=1), who)
    if counted:
        case.emit("context.budget", s.BudgetBody(basis="observed", before=counted[0], after=counted[1]))
    _, end = case.ask([{"role": "system", "content": "short"}, USER], tools=tools)
    trial = case.end(s.ThreadBody(summary_known=True, summary_sha256=summary.sha256, messages=(message("user", "go", id="u"), end)))
    return trial, grade._grade(tmp_path, trial, staged)


def conflicts(row):
    return {f"{rule['rule']}.{field}" for rule in row["rules"] for field, state in rule["fields"].items() if state == "conflict"}


@pytest.mark.parametrize("who", ["main", SUMMARY])
@pytest.mark.parametrize("roles", [False, True], ids=["as text", "with roles"])
@pytest.mark.parametrize("returned", ["AB", "BA"])
def test_parallel_results_and_a_summary_that_reads_them(tmp_path, returned, roles, who):
    _, row = compacted(tmp_path, returned, roles, who)
    assert (conflicts(row), row["triage"], row["passed"]) == (set(), "behavior", True)


def test_a_summary_may_not_read_a_result_that_no_tool_gave(tmp_path):
    _, row = compacted(tmp_path, roles=True, forged=True)
    assert conflicts(row) == {"tools.results"}


def test_a_count_of_one_actor_does_not_pass_for_a_count(tmp_path):
    trial, _ = compacted(tmp_path, who=SUMMARY)
    view = evidence.View(trial, rules.evaluate(trial), trial.task.checks[0], tmp_path)
    with pytest.raises(Missing, match="other actors"):
        view.count("context.rewrite")
    assert [view.count("context.rewrite", actor=actor) for actor in ("main", SUMMARY, None)] == [0, 1, 1]


@pytest.mark.parametrize(("counted", "proven"), [(None, False), ((5, 1), True), ((5, 2), True), ((6, 1), False), ((5, 4), False)])
def test_kept_is_proven_by_a_second_count_or_accepted_by_name(tmp_path, counted, proven):
    trial, _ = compacted(tmp_path, counted=counted)
    results = rules.evaluate(trial)

    def read(**need):
        check = trial.task.checks[0].model_copy(update={"needs": (REWRITE.model_copy(update=need),)})
        return evidence.View(trial, results, check, tmp_path).facts("context.rewrite")[0].body.kept

    assert next(x for x in results if x.rule == "rewrites").fields["kept"] == ("agree" if proven else "unknown")
    assert read(claims=("kept",)) == 1
    if proven:
        assert read() == read(fields=("kept",)) == 1
    else:
        with pytest.raises(Missing, match="only the host's word"):
            read()
        with pytest.raises(Missing, match="closed"):
            read(fields=("kept",))


def test_a_child_nobody_compared_stays_the_hosts_word(tmp_path):
    child = "sub:worker#1"
    spec = e.Script(((e.Reply(text=ANSWER),),), {child: e.Reply(text="child")})
    frozen, _ = make_plan(manifest({"model.answer": ("main", "sub")}), spec, WIRE)
    case = Exchange(tmp_path, frozen, 0, spec)
    case.ask([USER])
    case.ask([USER], child)
    trial = case.end()
    need = r.Need(tap="model.answer", level="independent", fields=("message",))
    results = rules.evaluate(trial)
    assert [evidence.assess(trial, results, need, actor).level for actor in ("main", child)] == ["independent", "closed"]
    view = evidence.View(trial, results, trial.task.checks[0].model_copy(update={"needs": (need,)}), tmp_path)
    assert len(view.facts("model.answer")) == 1
    with pytest.raises(Missing):
        view.facts("model.answer", actor=None)


@pytest.mark.parametrize(
    ("first", "second", "shown"),
    [
        (dict(temperature=0), dict(temperature=1), True),
        (dict(role="system"), dict(role="developer"), True),
        (dict(text="be brief"), dict(text="be long"), True),
        (dict(), dict(), False),
        (dict(id="msg_1", key="a"), dict(id="msg_2", key="b"), False),
    ],
    ids=["control", "role", "text", "only the directory", "only ids"],
)
def test_a_launch_setting_is_shown_by_what_the_model_was_asked(tmp_path, first, second, shown):
    spec = e.Script(((e.Reply(text=ANSWER),),))
    frozen, staged = make_plan(manifest(), spec, WIRE)
    rows = []
    for i, arm in enumerate((first, second)):
        case, home = Exchange(tmp_path, frozen, i, spec), f"/private/var/folders/x/chp-{i}/home"
        said = {"role": arm.get("role", "system"), "content": f"{arm.get('text', 'hello')} cwd={home.removeprefix('/private') if i else home}/work"}
        case.ask([said | ({"id": arm["id"]} if "id" in arm else {}), USER], **({"temperature": arm["temperature"]} if "temperature" in arm else {}), prompt_cache_key=arm.get("key", "k"))
        trial = case.end()
        rows.append(grade._grade(tmp_path, replace(trial, record=trial.record.model_copy(update={"home": home})), staged))
    assert report.compare(rows, frozen)["included"][0]["effect"] == ("shown" if shown else "not shown")


def test_the_same_text_in_another_form_is_not_a_lost_message(tmp_path):
    spec = e.Script(((e.Reply(calls=(("read", {}),)), e.Reply(text=ANSWER)),))
    for second, state in (([{"type": "text", "text": "go"}], "agree"), ("something else", "conflict")):
        root = tmp_path / state
        root.mkdir()
        frozen, _ = make_plan(manifest(DEFAULT), spec, WIRE)
        case = Exchange(root, frozen, 0, spec)
        answer, issued = case.ask([USER])
        case.emit("conversation", s.ConversationBody(message=message("tool", "x", call_id=issued.calls[0].id, id="t", name="read")))
        case.ask([{"role": "user", "content": second}, answer, {"role": "tool", "content": "x", "tool_call_id": issued.calls[0].id}])
        assert rules.history(case.end()).fields["history"] == state


def _served(dialect, stream, *frames):
    path = "/v1/chat/completions" if dialect == "openai.chat" else "/v1/responses"
    asked = d.read(path, json.dumps({"model": "m", "stream": stream, "messages": [USER], "input": "go"}).encode())
    raw = b"".join(b"data: " + d.canonical(f).encode() + b"\n\n" for f in frames) + (b"data: [DONE]\n\n" if dialect == "openai.chat" else b"") if stream else d.canonical(frames[0]).encode()
    return d.live_served(asked, raw)[0]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(("reason", "finish"), [("max_output_tokens", "length"), ("content_filter", "content_filter")])
def test_a_provider_that_stops_early_says_so_on_both_routes(stream, reason, finish):
    usage = {"input_tokens": 8, "output_tokens": 2, "total_tokens": 10, "input_tokens_details": {"cached_tokens": 6}}
    output = [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "par"}]}]
    response = {"object": "response", "status": "incomplete", "incomplete_details": {"reason": reason}, "output": output, "usage": usage}
    got = _served("openai.responses", stream, {"type": "response.incomplete", "response": response} if stream else response)
    assert got["finish"] == finish and got["text_sha256"] == d.digest("par") and d.cached(got["usage"]) == 6
    choice = {"index": 0, "finish_reason": finish, "delta" if stream else "message": {"role": "assistant", "content": "par"}}
    assert _served("openai.chat", stream, {"choices": [choice]})["finish"] == finish


@pytest.mark.parametrize("status", [{"status": "incomplete"}, {"status": "incomplete", "incomplete_details": {"reason": "other"}}, {"status": "failed"}])
def test_an_answer_that_stopped_for_no_known_reason_is_no_answer(status):
    with pytest.raises(d.DialectError):
        _served("openai.responses", False, {"object": "response", "output": [], **status})
