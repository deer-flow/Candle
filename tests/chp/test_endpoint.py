"""The model endpoint records what reached it, whatever the client claims."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from candle.chp import dialects
from candle.chp.endpoint import Attribution, Endpoint, Reply, Script


def post(endpoint, body, *, path="/v1/chat/completions", key=None, **headers):
    port = int(endpoint.base_url.split(":")[2].split("/")[0])
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("POST", path, json.dumps(body), {"authorization": f"Bearer {key or endpoint.key}", "content-type": "application/json", **headers})
    response = connection.getresponse()
    return response.status, response.read()


def chat(*texts, **more):
    return {"model": "m", "messages": [{"role": "user", "content": text} for text in texts], **more}


@pytest.fixture
def opened(tmp_path):
    def make(script, **options):
        return Endpoint(script, tmp_path / "ledger.jsonl", tmp_path / "bodies", **options)

    return make


def test_a_repeated_request_is_the_same_step_and_a_new_one_is_the_next(opened, tmp_path):
    script = Script(((Reply(calls=(("ls", {"path": "/"}),)), Reply(text="done")),))
    with opened(script) as endpoint:
        endpoint.open_turn(1)
        first, again = post(endpoint, chat("a")), post(endpoint, chat("a"))
        assert json.loads(first[1])["choices"] == json.loads(again[1])["choices"]
        assert endpoint.player.unplayed() == 1
        assert json.loads(post(endpoint, chat("a", "b"))[1])["choices"][0]["message"]["content"] == "done"
        assert endpoint.player.unplayed() == 0
    lines = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert [line["script"]["step"] for line in lines] == [1, 1, 2]
    assert [line["script"]["attempt"] for line in lines] == [1, 2, 1]
    assert all((tmp_path / "bodies" / line["body_sha256"]).is_file() for line in lines)


def test_equal_requests_are_two_decisions_only_when_the_host_stamped_them_so(opened):
    with opened(Script(((Reply(text="one"), Reply(text="two")),))) as endpoint:
        endpoint.open_turn(1)
        post(endpoint, chat("a"), **{"x-chp-call": "c1"})
        post(endpoint, chat("a"), **{"x-chp-call": "c2"})
        assert [record["script"]["step"] for record in endpoint.records] == [1, 2]
        assert endpoint.records[0]["input_sha256"] == endpoint.records[1]["input_sha256"]


def test_a_failure_recovers_after_its_times(opened):
    with opened(Script(((Reply(text="ok", status=429, times=1),),))) as endpoint:
        endpoint.open_turn(1)
        assert [post(endpoint, chat("a"))[0] for _ in range(2)] == [429, 200]
        assert [record["outcome"] for record in endpoint.records] == ["failed", "answered"]


def test_a_dropped_call_gets_no_answer_and_is_recorded(opened):
    with opened(Script(((Reply(drop=True),),))) as endpoint:
        endpoint.open_turn(1)
        with pytest.raises((http.client.HTTPException, ConnectionError)):
            post(endpoint, chat("a"))
        assert endpoint.records[0]["outcome"] == "dropped"


def test_a_blocked_call_is_recorded_before_it_ends(opened):
    seen = threading.Event()
    with opened(Script(((Reply(block=True),),)), on_request=lambda _: seen.set()) as endpoint:
        endpoint.open_turn(1)
        client = threading.Thread(target=lambda: pytest.raises((http.client.HTTPException, ConnectionError), post, endpoint, chat("a")))
        client.start()
        assert seen.wait(5) and client.is_alive()
        endpoint.release()
        client.join(5)
        assert not client.is_alive()


@pytest.mark.parametrize("turn", [0, 2])
def test_a_call_the_script_cannot_answer_is_a_fault_of_the_script(opened, turn):
    with opened(Script(((Reply(text="x"),),))) as endpoint:
        if turn:
            endpoint.open_turn(turn)
        assert post(endpoint, chat("a"))[0] == 400
        assert endpoint.player.faults and endpoint.records[0]["outcome"] == "fault"


def test_a_step_past_the_end_of_the_turn_is_a_fault(opened):
    with opened(Script(((Reply(text="x"),), (Reply(text="next turn"),)))) as endpoint:
        endpoint.open_turn(1)
        assert [post(endpoint, chat("a"))[0], post(endpoint, chat("b"))[0]] == [200, 400]


def test_declared_rules_name_the_actor_and_keep_it_off_the_main_track(opened):
    rules = [{"header": "x-host-turn", "json": "kind", "map": {"compaction": "system:compaction"}}]
    script = Script(((Reply(text="main"),),), {"system:compaction": Reply(text="summary")})
    with opened(script, attribution=Attribution(rules)) as endpoint:
        endpoint.open_turn(1)
        assert b"summary" in post(endpoint, chat("s"), **{"x-host-turn": '{"kind": "compaction"}'})[1]
        assert b"main" in post(endpoint, chat("a"), **{"x-host-turn": '{"kind": "turn"}'})[1]
        assert [(record["actor"], record["actor_basis"]) for record in endpoint.records] == [("system:compaction", "stamped"), ("main", "default")]


def test_an_actor_without_an_answer_is_a_fault(opened):
    with opened(Script(((Reply(text="x"),),))) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, chat("a"), **{"x-chp-actor": "sub:research"})[0] == 400


def test_another_key_is_refused_and_leaves_no_record(opened):
    with opened(Script(((Reply(text="x"),),))) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, chat("a"), key="wrong")[0] == 401
        assert endpoint.records == []


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("path", ["/v1/responses", "/v1/chat/completions"])
def test_both_formats_say_the_same_in_both_transports(opened, path, stream):
    body = {"stream": stream, "tools": [{"type": "function", "name": "ls"}]}
    body |= {"input": [{"type": "message", "role": "user", "content": "a"}]} if path.endswith("responses") else {"messages": [{"role": "user", "content": "a"}]}
    with opened(Script(((Reply(text="hé", calls=(("ls", {"path": "é"}),)),),))) as endpoint:
        endpoint.open_turn(1)
        status, raw = post(endpoint, body, path=path)
        assert status == 200
        if stream:
            assert raw.startswith((b"data: ", b"event: ")) and "hé" in raw.decode()
        else:
            assert json.loads(raw)["usage"]
        assert endpoint.records[0]["served"]["calls"][0]["id"] == "call_0_0_0"
        assert endpoint.records[0]["messages"] == 1


def test_a_body_that_is_no_request_is_recorded_as_a_fault(opened):
    with opened(Script(((Reply(text="x"),),))) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, {"messages": "no"})[0] == 400
        assert endpoint.records[0]["outcome"] == "fault"


def test_the_gate_refuses_before_the_script_moves(opened):
    answers = iter(["no assembly for this run", None])
    with opened(Script(((Reply(text="x"),),)), admit=lambda actor: next(answers)) as endpoint:
        endpoint.open_turn(1)
        assert [post(endpoint, chat("a"))[0] for _ in range(2)] == [403, 200]
        assert [record["outcome"] for record in endpoint.records] == ["refused", "answered"]
        assert endpoint.records[1]["script"]["attempt"] == 1


def test_a_tool_of_a_namespace_is_called_the_way_it_was_offered(opened):
    tools = [{"type": "namespace", "name": "lent", "tools": [{"type": "function", "name": "present"}]}, {"type": "function", "name": "a.b"}, {"type": "web_search"}]
    with opened(Script(((Reply(calls=(("lent.present", {}), ("a.b", {}))),),))) as endpoint:
        endpoint.open_turn(1)
        output = json.loads(post(endpoint, {"input": "hi", "tools": tools}, path="/v1/responses")[1])["output"]
        assert [(item.get("namespace"), item["name"]) for item in output] == [("lent", "present"), (None, "a.b")]
        body = (endpoint._bodies / endpoint.records[0]["body_sha256"]).read_bytes()
        assert dialects.read("/responses", body).tool_names == ["a.b", "lent.present", "web_search"]
        again = dialects.read("/responses", json.dumps({"input": output}).encode())
        assert [call.name for message in again.messages for call in message.calls] == ["lent.present", "a.b"]


def test_text_parts_say_what_their_text_says():
    parts = [{"type": "input_text", "text": "a"}, {"type": "input_text", "text": "b"}]
    assert dialects.content_digest(parts) == dialects.content_digest("ab") == dialects.digest("ab")
    assert dialects.content_digest([*parts, {"type": "image"}]) != dialects.content_digest("ab")


def test_model_sources_are_mutually_exclusive(opened):
    from candle.chp.records import Upstream

    upstream = Upstream(url="http://127.0.0.1:1/v1", model="chosen", dialect="openai.chat", key="CHP_TEST_PROVIDER")
    with pytest.raises(ValueError, match="one model source"):
        opened(None)
    with pytest.raises(ValueError, match="one model source"):
        opened(Script(()), upstream=upstream, values={upstream.key: "fixture-only-key"})
