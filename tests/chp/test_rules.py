from copy import deepcopy

import pytest
from trialkit import OUT, Kit, check, msg

from candle.chp import grade, rules
from candle.chp.archive import sha
from candle.chp.dialects import digest
from candle.chp.peer import encode


def result(k, rule, field, triage):
    row = grade.grade_trial(k.root, k.plan, k.slot)
    assert row["triage"] == triage, (row["reason"], row["rules"])
    assert (row["passed"] is None) == (triage in ("blocked", "eval_error"))
    assert next(r for r in row["rules"] if r["rule"] == rule)["fields"][field] == "conflict"


@pytest.mark.parametrize(
    ("mutation", "rule", "field", "verdict"),
    [
        ("drop", "stream", "k", "eval_error"),
        ("repeat", "stream", "k", "eval_error"),
        ("reorder", "stream", "k", "eval_error"),
        ("count", "stream", "facts", "eval_error"),
        ("digest", "stream", "facts_sha256", "eval_error"),
        ("closure", "stream", "closures", "eval_error"),
        ("wire-drop", "stream", "wire", "eval_error"),
        ("wire-repeat", "stream", "wire", "eval_error"),
        ("wire-order", "stream", "wire", "eval_error"),
        ("run", "runs", "ownership", "blocked"),
        ("stop", "runs", "stop", "blocked"),
        ("status", "runs", "status", "blocked"),
        ("end", "runs", "runs", "blocked"),
        ("assembly", "assembly", "fingerprint", "behavior"),
        ("offered", "assembly", "tools", "behavior"),
        ("tools", "requests", "tools", "behavior"),
        ("attempt", "requests", "attempts", "behavior"),
        ("role", "requests", "messages", "behavior"),
        ("answer", "answers", "messages", "behavior"),
        ("call", "answers", "calls", "behavior"),
        ("unreported", "answers", "messages", "behavior"),
        ("issuer", "tools", "calls", "behavior"),
        ("duplicate", "tools", "results", "behavior"),
        ("visible", "tools", "visible", "behavior"),
        ("gap", "tools", "attempts", "behavior"),
        ("open", "tools", "attempts", "behavior"),
        ("orphan", "tools", "calls", "behavior"),
        ("vanished", "history", "history", "eval_error"),
        ("across", "history", "history", "eval_error"),
        ("shuffled", "history", "history", "eval_error"),
        ("rewrite-pass", "rewrites", "passes", "behavior"),
        ("rewrite-count", "rewrites", "passes", "behavior"),
        ("rewrite-order", "rewrites", "sources", "behavior"),
        ("rewrite-fake", "rewrites", "sources", "behavior"),
        ("rewrite-reuse", "rewrites", "sources", "behavior"),
        ("rewrite-still", "rewrites", "retained", "behavior"),
        ("rewrite-summary", "rewrites", "summary", "behavior"),
        ("rewrite-call", "rewrites", "calls", "behavior"),
        ("rewrite-wire", "rewrites", "retained", "behavior"),
        ("total", "usage", "total", "behavior"),
        ("calls", "usage", "calls", "behavior"),
        ("delivery", "delivery", "presented", "behavior"),
        ("fault", "script", "fault", "eval_error"),
        ("unplayed", "script", "unplayed", "eval_error"),
        ("early", "cuts", "before", "blocked"),
        ("staged", "cuts", "after", "blocked"),
        ("final", "cuts", "final", "blocked"),
        ("snapshot", "cuts", "snapshots", "blocked"),
    ],
)
def test_single_mutation(tmp_path, mutation, rule, field, verdict):
    k = Kit(tmp_path, compact=mutation.startswith("rewrite"))

    def body(tap, index=0):
        return k.fact(tap, index)["body"]

    before = k.write()
    assert not any("conflict" in r.fields.values() for r in rules.evaluate(before))
    frames = k.frames()
    ok = frames[-1]["frame"]["ok"]
    if rule == "stream" and field != "wire":
        match mutation:
            case "drop":
                frames.pop(2)
            case "repeat":
                frames.insert(2, frames[2])
            case "reorder":
                frames[2], frames[3] = frames[3], frames[2]
            case "count":
                ok["facts"] -= 1
            case "digest":
                ok["facts_sha256"] = digest("wrong")
            case "closure":
                ok["taps"]["delivery"]["opened"] += 1
        k.write(frames)
    else:
        match mutation:
            case "wire-drop":
                k.wire.pop(0)
            case "wire-repeat":
                k.wire.insert(0, k.wire[0])
            case "wire-order":
                k.wire.reverse()
            case "run":
                k.fact("conversation")["run"] = "r2"
            case "status":
                body("run.end")["status"] = "cancelled"
            case "stop":
                body("run.end")["stop"] = {"kind": "limit", "code": "turn"}
            case "end":
                k.facts.remove(k.fact("run.end"))
            case "assembly":
                body("assembly", 1)["model"] = "foreign"
            case "offered":
                req = k.body(0)
                req["tools"].append({"name": "other"})
                k.replace_body(0, req)
            case "tools":
                body("model.request")["tools"].append("other")
            case "attempt":
                body("model.request")["attempt"] = 2
            case "role":
                body("model.request")["messages"][1]["role"] = "assistant"
            case "answer":
                body("model.answer")["message"]["sha256"] = digest("bogus")
            case "call":
                body("model.answer")["message"]["calls"][0]["id"] = "fake"
            case "unreported":
                k.facts.remove(k.fact("model.answer"))
            case "issuer":
                body("tool.raw")["response"] = "another"
            case "duplicate":
                body("tool.raw", 1)["results"] *= 2
            case "visible":
                body("tool.visible", 1)["results"][0]["sha256"] = digest("fake")
            case "gap":
                body("tool.raw")["attempt"] = 2
            case "open":
                k.facts.remove(k.fact("tool.visible", 1))
            case "orphan":
                body("conversation", 1)["message"]["call_id"] = "unknown"
            case "across" | "vanished" | "shuffled":
                i = 1 if mutation == "vanished" else 2
                req = k.body(i)
                if mutation == "shuffled":
                    req["messages"].reverse()
                else:
                    req["messages"].pop(1)
                k.replace_body(i, req)
            case "rewrite-pass":
                k.facts.remove(k.fact("context.pass"))
            case "rewrite-count":
                body("context.pass")["removed"] += 1
            case "rewrite-order":
                body("context.rewrite")["removed"].reverse()
            case "rewrite-fake":
                body("context.rewrite")["removed"][3] = digest("invented")
            case "rewrite-reuse":
                body("context.rewrite")["removed"][3] = digest("a")
            case "rewrite-still":
                body("thread.final")["messages"].append(msg("user", "a"))
            case "rewrite-summary":
                body("thread.final")["summary_sha256"] = digest("other")
            case "rewrite-call":
                body("context.pass")["cached"] = False
            case "rewrite-wire":
                req = k.body(2)
                req["messages"].append({"role": "user", "content": "a"})
                k.replace_body(2, req)
            case "total":
                body("run.end")["usage"]["total"] = 1
            case "calls":
                body("run.end")["calls"] = 1
            case "delivery":
                body("delivery")["presented"] = ["deliver/no"]
            case "fault":
                k.record["script_faults"] = ["no step"]
            case "unplayed":
                k.record["turns"][0]["unplayed"] = 1
            case "early":
                k.cuts["1-before.json"]["files"]["inputs/b"] = sha(b"last")
            case "staged":
                k.cuts["1-after.json"]["files"]["inputs/a"] = sha(b"other")
            case "final":
                k.files["files/" + OUT] = b"other"
            case "snapshot":
                k.files["snapshots/1/" + OUT] = b"other"
            case _:
                raise AssertionError(mutation)
        k.write()
    result(k, rule, field, verdict)


def test_translation_replays_only_sourced_facts_with_fresh_k(tmp_path):
    k = Kit(tmp_path)
    k.fact("model.answer")["src"] = dict(file="journal", line=1)
    k.files["native/journal"] = b"source\n"
    fact = next(f["frame"] for f in k.frames() if f["frame"].get("src"))
    fact["k"] = 1
    for same in (True, False):
        if not same:
            fact["body"]["message"]["sha256"] = digest("different")
        frames = [dict(way="out", frame=dict(call="translate", q=1, args={})), dict(way="in", frame=fact), dict(way="in", frame=dict(q=1, ok=dict(facts=1, facts_sha256=sha(encode(fact)), quiescent=True, runs=[], native={}, taps={})))]
        k.files["translate.jsonl"] = b"".join(encode(dict(f, at_ms=i)) for i, f in enumerate(frames))
        trial = k.write()
        assert rules.translation(trial).fields["facts"] == ("agree" if same else "conflict")
        if not same:
            result(k, "translation", "model.answer", "behavior")


def test_hidden_rewrite_with_consistent_host_counts(tmp_path):
    k = Kit(tmp_path, compact=True)
    k.facts = [f for f in k.facts if f["tap"] not in ("context.pass", "context.rewrite")]
    k.fact("thread.final")["body"]["summary_sha256"] = None
    trial = k.write()
    assert set(rules.stream(trial).fields.values()) == {"agree"}
    result(k, "history", "history", "eval_error")


def test_history_keeps_multiplicity_and_allows_a_named_edit(tmp_path):
    k = Kit(tmp_path)
    req = k.body(0)
    req["messages"].append(req["messages"][1])
    k.replace_body(0, req)
    assert rules.history(k.write()).fields["history"] == "conflict"
    k.fact("model.request", 1)["body"]["messages"][1]["edits"] = [dict(kind="merge", source_sha256=digest("a"))]
    assert rules.history(k.write()).fields["history"] == "agree"


@pytest.mark.parametrize(("declared", "lose", "field"), [(True, False, "agree"), (False, False, "conflict"), (True, True, "conflict")])
def test_a_new_order_needs_a_declared_rewrite_and_excuses_no_loss(tmp_path, declared, lose, field):
    k = Kit(tmp_path, compact=True)
    last = max(i for i, row in enumerate(k.wire) if row["actor"] == "main")
    before = k.body(last - 1 if k.wire[last - 1]["actor"] == "main" else last - 2)
    kept = {"role": "user", "content": "context written anew"}
    first = next(i for i, row in enumerate(k.wire) if row["actor"] == "main")
    for i in range(first, last):
        body = k.body(i)
        body["messages"].insert(1, kept)
        k.replace_body(i, body)
    after = k.body(last)
    if not lose:
        after["messages"].append(kept)
    k.replace_body(last, after)
    if not declared:
        k.facts = [fact for fact in k.facts if fact["tap"] != "context.rewrite"]
        gone = [message for message in before["messages"] if message not in after["messages"] and message["role"] != "system"]
        after["messages"][1:1] = gone
        k.replace_body(last, after)
    result = rules.history(k.write())
    assert result.fields["history"] == field
    assert ("lost" if lose else "moved" if not declared else "") in result.detail


def test_retained_duplicates_and_bounded_search(tmp_path, monkeypatch):
    k = Kit(tmp_path, compact=True, checks=[check("context.rewrite", "reconciled")])
    extra = deepcopy(k.fact("conversation"))
    extra["body"]["message"]["id"] = "another"
    k.facts.insert(1, extra)
    k.fact("thread.final")["body"]["messages"].append(msg("user", "a", id="another"))
    t = k.write()
    assert rules.rewrites(t).fields["retained"] == "agree"
    monkeypatch.setattr(rules, "_MAX_STEPS", 1)
    assert rules.rewrites(t).fields["sources"] == "unknown"
    assert grade.grade_trial(k.root, k.plan, k.slot)["triage"] == "eval_error"


def test_raw_retry_does_not_duplicate_visible_result(tmp_path):
    k = Kit(tmp_path)
    start, end = (k.fact("tool.raw", i) for i in (0, 1))
    second = [deepcopy(start), deepcopy(end)]
    for f in second:
        f["body"]["attempt"] = 2
    end["body"].update(outcome="raised", exception="Transient", results=[])
    i = k.facts.index(end) + 1
    k.facts[i:i] = second
    assert set(rules.tools(k.write()).fields.values()) == {"agree"}


@pytest.mark.parametrize("name", ["input", "output", "total"])
def test_a_run_cannot_cost_more_than_the_endpoint_served(tmp_path, name):
    k = Kit(tmp_path)
    assert rules.usage(k.write()).fields[name] == "agree"
    k.fact("run.end")["body"]["usage"][name] += 1
    assert rules.usage(k.write()).fields[name] == "conflict"


def test_rewrite_can_name_the_original_of_an_edited_wire_copy(tmp_path):
    k = Kit(tmp_path, compact=True)
    for i in (0, 1):
        req = k.body(i)
        req["messages"][1]["content"] = "framed a"
        k.replace_body(i, req)
        m = k.fact("model.request", i)["body"]["messages"][1]
        m.update(sha256=digest("framed a"), edits=[dict(kind="frame", source_sha256=digest("a"))])
    assert rules.history(k.write()).fields["history"] == "agree"
    m["sha256"] = digest("not the wire copy")
    assert rules.history(k.write()).fields["history"] == "conflict"


@pytest.mark.parametrize("orphan", [True, False])
def test_extra_tool_result_on_wire(tmp_path, orphan):
    k = Kit(tmp_path)
    request = k.body(1)
    extra = deepcopy(request["messages"][-1])
    if orphan:
        extra["tool_call_id"] = "not-issued"
    request["messages"].append(extra)
    k.replace_body(1, request)
    t = k.write()
    assert rules.tools(t).fields["calls" if orphan else "results"] == "conflict"


def test_zero_underreport_does_not_hide_behind_components(tmp_path):
    k = Kit(tmp_path)
    k.fact("run.end")["body"]["usage"]["total"] = 0
    assert rules.usage(k.write()).fields["total"] == "conflict"


def test_omitted_attempt_number_is_unknown(tmp_path):
    k = Kit(tmp_path)
    k.fact("model.request")["body"]["attempt"] = None
    assert rules.requests(k.write()).fields["attempts"] == "unknown"


def test_tool_id_reused_by_a_later_response(tmp_path):
    k = Kit(tmp_path)
    call = k.fact("model.answer")["body"]["message"]["calls"][0]
    k.fact("model.answer", 1)["body"]["message"]["calls"].append(call)
    # Exercise the identity join directly on parsed facts.
    again = deepcopy(k.fact("conversation", 1))
    again["body"]["message"]["id"] = "again"
    k.facts.insert(k.facts.index(k.fact("run.end")), again)
    first = k.write()
    issued, journal = rules._issuers(first)
    assert len(issued) == len(journal) == 2
    assert {key[2] for key in journal} == {"resp_1", "resp_2"}
    assert all(len(group) == 1 for group in journal.values())


@pytest.mark.parametrize("case", ["attempt", "track", "tail"])
def test_script_ledger_rechecked(tmp_path, case):
    k = Kit(tmp_path, retry=True)
    if case == "tail":
        k.wire.pop()
    elif case == "attempt":
        k.wire[2]["script"]["attempt"] = 7
    else:
        k.wire[1]["script"]["track"] = "system:other"
    k.write()
    result(k, "script", "unplayed" if case == "tail" else "fault", "eval_error")


def test_out_of_turn_wire_clock(tmp_path):
    k = Kit(tmp_path)
    k.wire[0]["at"] = 2
    k.write()
    result(k, "stream", "clock", "eval_error")


@pytest.mark.parametrize(
    ("offer", "expected"), [("absent", "unknown"), (None, "unknown"), ([], "agree"), ([{"name": "look"}], "agree"), ([{"name": "foreign"}], "conflict"), ([{"type": "namespace", "name": "n", "tools": [{"name": "look"}]}], "conflict")]
)
def test_access_reads_each_wire_offer(tmp_path, offer, expected):
    k = Kit(tmp_path, retry=True)
    assert rules.access(k.write()).fields["tools"] == "unknown"
    exp = k.plan.experiment.model_copy(update={"tools": ("look", "unused")})
    k.plan = k.plan.model_copy(update={"experiment": exp})
    k.record["plan_sha256"] = k.plan.sha256
    req = k.body(1)
    if offer == "absent":
        del req["tools"]
    else:
        req["tools"] = offer
    k.replace_body(1, req)
    assert k.wire[1]["outcome"] == "failed"
    t = k.write()
    assert rules.access(t).fields["tools"] == expected
    row = grade.grade_trial(tmp_path, k.plan, k.slot)
    assert row["triage"] == ("behavior" if expected == "agree" else "eval_error")
    k.wire[1]["actor"] = "sub:client#2"
    assert rules.access(k.write()).fields["tools"] == expected


def test_final_cannot_point_to_an_earlier_run(tmp_path):
    k = Kit(tmp_path)
    assert rules.runs(k.write()).fields["ownership"] == "agree"
    k.fact("thread.final").update(turn=1, run="r1")
    assert rules.runs(k.write()).fields["ownership"] == "conflict"
    assert grade.grade_trial(tmp_path, k.plan, k.slot)["passed"] is None


def test_final_identity_is_optional_and_matches_only_the_last_run(tmp_path):
    k = Kit(tmp_path)
    k.fact("run.end")["body"]["state_id"] = "old"
    k.fact("run.end", 1)["body"]["state_id"] = "latest"
    assert rules.runs(k.write()).fields["state_id"] == "unknown"
    k.fact("thread.final")["body"]["state_id"] = "latest"
    assert rules.runs(k.write()).fields["state_id"] == "agree"
    k.fact("thread.final")["body"]["state_id"] = "old"
    assert rules.runs(k.write()).fields["state_id"] == "conflict"
    assert grade.grade_trial(tmp_path, k.plan, k.slot)["passed"] is None


def test_summary_calls_reconcile_only_within_their_turn(tmp_path):
    k = Kit(tmp_path, compact=True)
    observed = k.fact("context.pass")["body"]
    observed.update(cached=False)
    k.wire[-1]["actor"] = "system:compaction"
    assert rules.rewrites(k.write()).fields["calls"] == "agree"
    k.wire[0]["actor"] = "system:compaction"
    assert rules.rewrites(k.write()).fields["calls"] == "conflict"
    k.wire[0]["turn"] = 2
    assert rules.rewrites(k.write()).fields["calls"] == "unknown"
    observed["calls"] = 2
    assert rules.rewrites(k.write()).fields["calls"] == "agree"
    for wrong in (1, 3):
        observed["calls"] = wrong
        assert rules.rewrites(k.write()).fields["calls"] == "conflict"
