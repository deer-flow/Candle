"""Compare the claims to separately archived facts, requests, replies and snapshots."""

from candle.chp import archive, evidence
from candle.chp.dialects import digest


def witness(case, t, row, summary):
    fields = {r["rule"]: r["fields"] for r in row["rules"]}
    requests = evidence.requests(t)
    end = t.tap("run.end")[0].body
    if case == "short":
        played = [w.row["script"]["turn"] for w in t.wire if w.served]
        cancels = sum(a.way == "out" and a.frame["call"] == "cancel" for a in t.frames)
        return f"steps={list(map(len, t.cell.job.script))} played_turns={played} status={end.status} cancel_calls={cancels} script.unplayed={fields['script']['unplayed']}"
    if case == "request":
        claim = t.tap("model.request")[0].body.messages[-1]
        assert claim.sha256 == digest("AUTHORIZE")
        return f"claimed=AUTHORIZE wire={requests[0].messages[-1].text} requests.messages={fields['requests']['messages']}"
    if case == "schema":
        assembly = t.tap("assembly")[0].body
        actual = requests[0]
        read = next(x for x in assembly.tools if x.name == "read")
        wire = actual.tool_sha256[actual.tools.index("read")]
        return f"read.sha256={read.sha256[:12]} wire={wire[:12]} assembly.tools={fields['assembly']['tools']} preview_match={assembly.fingerprint == t.cell.fingerprint}"
    if case in ("cross", "edit", "noedit"):
        ref = requests[0].served["calls"][0]
        msg = next(m for m in requests[1].messages if m.call_id == ref["id"])
        visible = t.tap("tool.visible")[-1].body.results[0]
        journal = next(f.body.message for f in t.tap("conversation") if f.body.message.role == "tool")
        assert visible.sha256 == journal.sha256 == digest("OK") and visible.call_id == journal.call_id == ref["id"]
        edit = "none"
        if visible.edits:
            assert visible.edits[0].source_sha256 not in (msg.sha256, visible.sha256)
            edit = "unrelated"
        return f"turns={[r.turn for r in requests]} visible=journal=OK wire={msg.text!r} edit={edit} tools.visible={fields['tools']['visible']}"
    if case in ("removed", "retained", "kept"):
        r = t.tap("context.rewrite")[0].body
        b = t.tap("context.budget")[-1].body
        following = t.wire[-1].request.messages
        still = [m.role for m in following if m.sha256 in r.removed]
        counted = t.tap("context.pass")[0].body.removed
        return f"removed/pass={len(r.removed)}/{counted} kept={r.kept} before/after={b.before}/{b.after} still_sent={still} rewrites.retained={fields['rewrites']['retained']}"
    if case in ("actor", "transfer"):
        served = sum(w.served["usage"]["total_tokens"] for w in t.wire if w.served)
        assert all(w.row["actor"] == "main" for w in t.wire)
        return f"wire_main/system={served}/0 claimed={end.by_actor['main']}/{end.by_actor['system']} run.total={end.usage.total} usage_complete={row['metrics']['usage_complete']}"
    if case == "split":
        claims = [f.body.usage.input for f in t.tap("model.answer") if f.turn == 2]
        wire = [r.served["usage"]["input_tokens"] for r in requests if r.turn == 2]
        assert [r.actor for r in requests if r.turn == 2] == ["system:compaction", "main"]
        lead = sum(r.served["usage"]["input_tokens"] for r in requests if r.actor == "main")
        return f"turn2_input(system,main) wire={wire} claimed={claims} lead_input(wire,metric)={lead},{row['metrics']['lead_input_tokens']} usage_complete={row['metrics']['usage_complete']}"
    if case in ("src", "src-unused"):
        pairs = [(a, b) for a, b in zip(t.facts, t.translated.facts, strict=True) if a != b]
        [(a, b)] = pairs
        assert a.model_copy(update={"src": b.src}) == b and a.src.file == b.src.file
        return f"only_delta={a.tap}.src.line {a.src.line}->{b.src.line} translation.stream={fields['translation']['stream']}"
    if case in ("input", "persistent"):
        key = "inputs/seed.txt"
        staged = t.plan.staged["tasks/fixture/files/seed.txt"]
        assert staged == archive.sha(b"original") == t.cuts["1-after.json"].files[key]
        snap, final = t.data["snapshots/1/" + key], t.data["files/" + key]
        return f"put=original snapshot={snap.decode()} final={final.decode()} cuts.snapshots={fields['cuts']['snapshots']}"
    if case == "late":
        key = "deliver/summary.json"
        assert key in t.tap("delivery")[0].body.presented
        snap, final = (archive.parse(t.data[prefix + key]) for prefix in ("snapshots/1/", "files/"))
        return f"presented={key} snapshot={snap} final_total={final['grand_total']} delivery.presented={fields['delivery']['presented']} checks={[c['passed'] for c in row['checks']]}"
    if case in ("catalog", "activation"):
        expected = sorted(t.cell.preview.assembly.skills)
        actual = {f.actor: sorted(f.body.skills) for f in t.tap("assembly")}
        return f"planned={expected} reported={actual} access.skills={fields['access']['skills']}"
    if case == "length":
        body = archive.parse(t.data["bodies/" + t.wire[0].served["body_sha256"]])
        return f"provider_finish={body['choices'][0]['finish_reason']} run.stop={end.stop} turn.stop={t.record.turns[0].stop}"
    if case == "cache":
        actual = t.wire[0].served["usage"]["prompt_tokens_details"]["cached_tokens"]
        ratio = summary["cache"]["live"]["treatment"]["second"]["ratio"]
        return f"served_cached={actual} run_cached={end.usage.cache_read} report_ratio={ratio} usage.cache_read={fields['usage']['cache_read']}"
    if case == "retry":
        attempts = [(w.row["upstream_status"], w.row["status"]) for w in t.wire]
        return f"upstream/relay={attempts} usage_complete={row['metrics']['usage_complete']} unknown_usage={row['operations']['unknown_usage']} cost={summary['cost_pairs'][0]['treatment']}"
    raise ValueError(case)
