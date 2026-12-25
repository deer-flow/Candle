"""Exercise both sides of a live connection with a loopback-only provider and invented credentials."""

from __future__ import annotations

import http.client
import json
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest

from candle.chp import dialects, relay, seal
from candle.chp.egress import Outside
from candle.chp.endpoint import Attribution, Endpoint
from candle.chp.records import Slot, TrialRecord, Upstream
from candle.chp.schema import Job, Setting

NAME = "CHP_TEST_PROVIDER"
KEY = "fictional-token-9472"
ACCOUNT = "private-project-713"
CHAT, RESPONSES = "openai.chat", "openai.responses"
ROUTE = {CHAT: "/v1/chat/completions", RESPONSES: "/v1/responses"}
JSON, SSE = "application/json", "text/event-stream"
USAGE = {"input_tokens": 17, "output_tokens": 2, "total_tokens": 23}
DETAILS = {"cached_tokens": 7}
CHAT_COUNTS = {"prompt_tokens": 17, "completion_tokens": 2, "total_tokens": 23, "prompt_tokens_details": DETAILS}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def event(value):
    return b"data: " + encode(value) + b"\r\n\r\n"


def delta(**fields):
    return event({"model": "revision-4", "choices": [{"delta": fields, "index": 0}]})


def response(dialect=CHAT, stream=False, counts=True):
    if dialect == CHAT:
        call = {"id": "abc", "function": {"name": "draw", "arguments": '{"x":2}'}}
        usage = {"usage": CHAT_COUNTS} if counts else {}
        if not stream:
            return encode({"model": "revision-4", "choices": [{"message": {"content": "café", "tool_calls": [call]}}], **usage})
        first = delta(role="assistant", content="ca", tool_calls=[{"index": 0, "id": "abc", "function": {"name": "dr", "arguments": '{"x":'}}])
        second = delta(content="fé", tool_calls=[{"index": 0, "function": {"name": "aw", "arguments": "2}"}}])
        last = event({"choices": [], **usage}) if counts else b""
        return first + second + last + b"data: [DONE]\n\n"
    output = [
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ca"}, {"type": "output_text", "text": "fé"}]},
        {"type": "function_call", "namespace": "kit", "call_id": "abc", "name": "draw", "arguments": '{"x": 2}'},
    ]
    value = {"model": "revision-4", "output": output}
    if counts:
        value["usage"] = {**USAGE, "input_tokens_details": DETAILS}
    if not stream:
        return encode(value)
    return event({"type": "response.created", "response": {"status": "in_progress"}}) + b"event: response.completed\r\n" + event({"type": "response.completed", "response": value})


class Provider:
    def __init__(self, root):
        self.root = root
        self.pending = deque()
        self.calls = []
        self.continue_ = threading.Event()
        self.started = threading.Event()

    def upstream(self, dialect=CHAT):
        return Upstream(url=self.url, model="chosen", dialect=dialect, key=NAME)

    def endpoint(self, dialect=CHAT, **options):
        return Endpoint(None, self.root / "wire.jsonl", self.root / "bodies", upstream=self.upstream(dialect), values=relay.resolve([NAME]), **options)

    def reply(self, body, *, kind=JSON, status=200, pause=None):
        self.pending.append((status, kind, body, pause))

    def private(self, *extra):
        archive = b"".join(p.read_bytes() for p in self.root.rglob("*") if p.is_file())
        for value in (self.url, urlsplit(self.url).netloc, KEY, ACCOUNT, "account-debug", "private-reason"):
            assert value.encode() not in archive + b"".join(extra)


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv(NAME, KEY)
    fake = Provider(tmp_path)

    class Handler(BaseHTTPRequestHandler):
        timeout = 2

        def log_message(self, *_):
            pass

        def do_POST(self):  # noqa: N802
            data = self.rfile.read(int(self.headers.get("content-length", 0)))
            fake.calls.append((self.path, dict((k.lower(), v) for k, v in self.headers.items()), data))
            fake.started.set()
            if not fake.pending:
                self.send_error(500)
                return
            status, kind, body, pause = fake.pending.popleft()
            if pause == 0:
                fake.continue_.wait(3)
            try:
                self.send_response(status, "private-reason")
                self.send_header("Content-Type", kind + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("OpenAI-Organization", ACCOUNT)
                self.send_header("X-Account-Id", ACCOUNT)
                self.send_header("Set-Cookie", "private-reason")
                self.send_header("Location", fake.url + "/redirect")
                self.end_headers()
                if pause:
                    self.wfile.write(body[:pause])
                    fake.continue_.wait(3)
                    body = body[pause:]
                self.wfile.write(body)
            except OSError:
                pass  # Client deliberately disconnected.

        do_GET = do_POST  # noqa: N815

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        fake.url = f"http://127.0.0.1:{server.server_port}/v1"
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield fake
        finally:
            fake.continue_.set()
            server.shutdown()
            thread.join(2)
            assert not thread.is_alive()


def request_body(dialect, stream):
    question = {"messages": [{"role": "user", "content": "hello"}]} if dialect == CHAT else {"input": "hello"}
    return {"model": "local", "stream": stream, "temperature": 0, **question}


def connect(endpoint, dialect=CHAT, stream=False, *, key=None, path=None, **headers):
    client = http.client.HTTPConnection("127.0.0.1", urlsplit(endpoint.base_url).port, timeout=3)
    client.request("POST", path or ROUTE[dialect], encode(request_body(dialect, stream)), {"Authorization": "Bearer " + (key or endpoint.key), "Content-Type": JSON, **headers})
    return client


def post(endpoint, *args, **kwargs):
    client = connect(endpoint, *args, **kwargs)
    try:
        with client.getresponse() as result:
            return result.status, result.read(), result.headers.as_bytes()
    finally:
        client.close()


@pytest.mark.parametrize("dialect", [CHAT, RESPONSES])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("counts", [True, False])
def test_live_receipt_replays_provider_counts_and_identity(provider, monkeypatch, dialect, stream, counts):
    body = response(dialect, stream, counts)
    provider.reply(body, kind=SSE if stream else JSON)
    with Outside(provider.root / "egress.jsonl") as proxy:
        for key, value in proxy.env.items():
            monkeypatch.setenv(key, "" if key.lower() == "no_proxy" else value)
        with provider.endpoint(dialect) as endpoint:
            monkeypatch.setenv(NAME, "changed-after-launch")
            endpoint.open_turn(1)
            status, data, headers = post(endpoint, dialect, stream, **{"x-chp-call": "host-call", "x-api-key": "client-only", "Cookie": "client-only"})
        assert proxy.records == []
    assert status == 200 and data == body
    provider.private(data, headers)
    assert len(provider.calls) == 1
    path, forwarded, payload = provider.calls[0]
    assert path == ROUTE[dialect] and forwarded["authorization"] == "Bearer " + KEY
    assert not {"x-chp-call", "x-api-key", "cookie"} & forwarded.keys()
    assert endpoint.key not in repr(provider.calls) and json.loads(payload) == request_body(dialect, stream) | {"model": "chosen"}
    row = json.loads((provider.root / "wire.jsonl").read_bytes())
    assert row["requested_model"] == "chosen" and row["served_model"] == "revision-4" and row["upstream_status"] == 200
    assert row["outcome"] == "answered" and row["claimed_call"] == "host-call" and "script" not in row
    assert endpoint.player.unplayed() == 0 and not endpoint.player.faults
    request = dialects.read(row["path"], (provider.root / "bodies" / row["body_sha256"]).read_bytes())
    assert request.model == "local"
    served = row["served"]
    assert (provider.root / "bodies" / served["body_sha256"]).read_bytes() == data
    assert dialects.live_served(request, data) == (served, "revision-4")
    assert served["text_sha256"] == dialects.digest("café")
    assert served["calls"] == [{"name": "draw" if dialect == CHAT else "kit.draw", "id": "abc", "args_sha256": dialects.digest({"x": 2})}]
    details = "prompt_tokens_details" if dialect == CHAT else "input_tokens_details"
    assert served["usage"] == ({**USAGE, details: DETAILS} if counts else None)


@pytest.mark.parametrize("dialect", [CHAT, RESPONSES])
def test_stream_first_event_arrives_while_provider_waits(provider, dialect):
    data = response(dialect, True)
    first = data.index(b"\r\n\r\n") + 4
    provider.reply(data, kind=SSE, pause=first)
    with provider.endpoint(dialect, timeout=2) as endpoint:
        endpoint.open_turn(1)
        client = connect(endpoint, dialect, True)
        try:
            with client.getresponse() as result:
                assert result.read(first) == data[:first]
                assert endpoint.records == []
                provider.continue_.set()
                assert result.read() == data[first:]
        finally:
            client.close()
        assert endpoint.records[0]["outcome"] == "answered"


def test_gate_and_actor_apply_to_every_host_retry(provider):
    admitted, recorded = [], []
    rules = [{"header": "X-Routing", "json": "role", "map": {"compress": "system:compaction"}}]

    def gate(actor):
        admitted.append(actor)
        return "missing assembly" if len(admitted) == 1 else None

    provider.reply(encode({"error": {"message": f"account-debug {KEY} {provider.url} {ACCOUNT}"}}), status=429)
    provider.reply(response())
    with provider.endpoint(admit=gate, attribution=Attribution(rules), on_request=recorded.append) as endpoint:
        endpoint.open_turn(2)
        assert post(endpoint, key="not-the-trial-key")[0] == 401
        assert post(endpoint)[0] == 403 and not provider.calls
        stamp = {"x-chp-call": "same-decision", "X-Routing": '{"role":"compress"}'}
        status, body, headers = post(endpoint, **stamp)
        assert status == 429 and len(provider.calls) == 1
        assert post(endpoint, **stamp)[0] == 200 and len(provider.calls) == 2
        assert recorded == endpoint.records
    assert admitted == ["main", "system:compaction", "system:compaction"] == [r["actor"] for r in recorded]
    assert [(r["outcome"], r["upstream_status"]) for r in recorded] == [("refused", None), ("failed", 429), ("answered", 200)]
    assert all(r["actor_basis"] == "stamped" and r["claimed_call"] == "same-decision" and r["turn"] == 2 for r in recorded[1:])
    assert "served" not in recorded[1] and "x-routing" not in provider.calls[1][1]
    provider.private(body, headers)


def test_unapproved_routes_and_dialects_never_forward(provider):
    with provider.endpoint() as endpoint:
        assert post(endpoint)[0] == 403
        endpoint.open_turn(1)
        assert post(endpoint, RESPONSES)[0] == 400
        assert post(endpoint, path="/other/chat/completions")[0] == 400
        assert [r["outcome"] for r in endpoint.records] == ["refused", "fault", "fault"]
        assert not endpoint.player.faults
    assert not provider.calls


@pytest.mark.parametrize("dialect", [CHAT, RESPONSES])
@pytest.mark.parametrize("stream", [False, True])
def test_provider_wrong_dialect_is_not_an_answer(provider, dialect, stream):
    provider.reply(response(CHAT if dialect == RESPONSES else RESPONSES, stream), kind=SSE if stream else JSON)
    with provider.endpoint(dialect) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, dialect, stream)[0] == 502
    assert endpoint.records[0]["upstream_status"] == 200 and "served" not in endpoint.records[0]


@pytest.mark.parametrize("status", [301, 307, 401, 503, 200])
def test_provider_redirects_and_errors_are_opaque(provider, status):
    provider.reply(encode({"error": {"message": f"account-debug {KEY} {provider.url} {ACCOUNT}"}}), status=status)
    with provider.endpoint() as endpoint:
        endpoint.open_turn(1)
        actual, data, headers = post(endpoint)
    assert actual == (status if status >= 400 else 502)
    assert len(provider.calls) == 1 and b"Location" not in headers
    assert endpoint.records[0]["upstream_status"] == status and "served" not in endpoint.records[0]
    provider.private(data, headers)


@pytest.mark.parametrize("mode", ["key", "account", "split", "stream-error"])
def test_no_private_echo_even_in_http_success(provider, mode):
    stream = mode in ("split", "stream-error")
    if mode == "split":
        body = delta(content=KEY[:9]) + delta(content=KEY[9:]) + b"data: [DONE]\n\n"
    elif mode == "stream-error":
        body = event({"error": {"message": f"account-debug {KEY} {provider.url}"}})
    else:
        text = {"key": KEY, "account": ACCOUNT}[mode]
        body = encode({"choices": [{"message": {"content": text}}]})
    provider.reply(body, kind=SSE if stream else JSON)
    with provider.endpoint() as endpoint:
        endpoint.open_turn(1)
        status, data, headers = post(endpoint, stream=stream)
    assert status == 502 and "served" not in endpoint.records[0] and KEY[:9].encode() not in data
    provider.private(data, headers)


def test_a_model_may_write_the_providers_public_address(provider):
    answer = json.loads(response())
    answer["choices"][0]["message"]["content"] = f"Use {provider.url} as the base address."
    provider.reply(encode(answer))
    with provider.endpoint() as endpoint:
        endpoint.open_turn(1)
        status, data, _ = post(endpoint)
    assert status == 200 and provider.url.encode() in data and "served" in endpoint.records[0]


@pytest.mark.parametrize(("cap", "after"), [(1000, 403), (None, 200)])
def test_an_answer_that_broke_off_may_have_cost_something(provider, cap, after):
    """With a limit nothing more is sent, because what was spent is no longer known. Without one the host may retry."""
    provider.reply(delta(content="unfinished"), kind=SSE)
    provider.reply(response())
    with provider.endpoint(max_tokens=cap) as endpoint:
        endpoint.open_turn(1)
        with pytest.raises(http.client.IncompleteRead):
            post(endpoint, CHAT, True)
        assert post(endpoint)[0] == after
    assert endpoint.records[-1].get("refusal") == ("usage unknown" if cap else None) and len(provider.calls) == (1 if cap else 2)


@pytest.mark.parametrize("dialect", [CHAT, RESPONSES])
def test_a_torn_stream_is_visibly_incomplete_and_never_served(provider, dialect):
    partial = delta(content="unfinished") if dialect == CHAT else event({"type": "response.output_text.delta", "delta": "unfinished"})
    provider.reply(partial, kind=SSE)
    with provider.endpoint(dialect) as endpoint:
        endpoint.open_turn(1)
        with pytest.raises(http.client.IncompleteRead) as torn:
            post(endpoint, dialect, True)
        assert torn.value.partial == partial
    row = endpoint.records[0]
    assert row["outcome"] == "dropped" and row["upstream_status"] == 200 and "served" not in row
    assert len(list((provider.root / "bodies").iterdir())) == 1
    with pytest.raises(dialects.DialectError):
        dialects.live_served(dialects.read(ROUTE[dialect], encode(request_body(dialect, True))), partial)


def test_timeout_stops_the_provider(provider):
    provider.reply(response(), pause=0)
    with provider.endpoint(timeout=0.2) as endpoint:
        endpoint.open_turn(1)
        status, data, headers = post(endpoint)
        provider.continue_.set()
        assert status == 504 and endpoint.records[0]["upstream_status"] is None and "served" not in endpoint.records[0]
        provider.private(data, headers)


def test_release_interrupts_inflight_forward(provider):
    provider.reply(response(), pause=0)
    with provider.endpoint(timeout=5) as endpoint, ThreadPoolExecutor(max_workers=1) as pool:
        endpoint.open_turn(1)
        future = pool.submit(post, endpoint)
        assert provider.started.wait(2)
        endpoint.release()
        try:
            assert future.result(1)[0] == 502
        finally:
            provider.continue_.set()
        assert post(endpoint)[0] == 403 and len(provider.calls) == 1


@pytest.mark.parametrize(("limit", "counts", "reason"), [(23, True, "max_tokens"), (20, True, "max_tokens"), (99, False, "usage unknown")])
def test_budget_serializes_the_stop_across_actors_and_turns(provider, limit, counts, reason):
    provider.reply(response(counts=counts), pause=0)
    queued = threading.Event()

    def admit(actor):
        if actor == "system:summary":
            queued.set()

    with provider.endpoint(max_tokens=limit, admit=admit) as endpoint, ThreadPoolExecutor(max_workers=2) as pool:
        endpoint.open_turn(1)
        first = pool.submit(post, endpoint)
        assert provider.started.wait(2)
        second = pool.submit(post, endpoint, **{"x-chp-actor": "system:summary"})
        assert queued.wait(1)
        provider.continue_.set()
        assert first.result(2)[0] == 200 and second.result(2)[0] == 403
        endpoint.open_turn(2)
        assert post(endpoint)[0] == 403
    assert len(provider.calls) == 1 and [row["refusal"] for row in endpoint.records[1:]] == [reason, reason]


def test_zero_token_cap_stops_first_forward(provider):
    with provider.endpoint(max_tokens=0) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint)[0] == 403 and endpoint.records[0]["refusal"] == "max_tokens"
    assert not provider.calls


def job(settings=None, value=None):
    return Job(task="test", texts=("prompt with $VARIABLE",), taps=(), change=Setting(lever="lever", path=("switch",), value=value), settings=settings or {})


@pytest.mark.parametrize("item", ["$A", "prefix ${A} suffix", {"$A": 0}, [None, {"nested": ("a$_TOKEN",)}]])
def test_aliases_never_enter_settings_or_overrides(monkeypatch, item):
    monkeypatch.setenv("A", KEY)
    monkeypatch.setenv("_TOKEN", KEY)
    for candidate in (job({"config": {"option": item}}), job(value=item)):
        with pytest.raises(ValueError, match="references") as refused:
            relay.check_settings(candidate)
        assert KEY not in str(refused.value)
    relay.check_settings(job({"context": {"price": "$4", "literal": ["normal", 0, None]}}))


@pytest.mark.parametrize("value", ["", "1234567", "    unsafe    ", "header\r\nInjected", "https://user:tiny@localhost/", "$UNRESOLVED"])
def test_short_and_unsafe_values_fail_at_launch(monkeypatch, value):
    monkeypatch.setenv(NAME, value)
    with pytest.raises(ValueError) as refused:
        relay.resolve([NAME])
    if value:
        assert value not in str(refused.value)


@pytest.mark.parametrize("other", [KEY, KEY[2:], KEY + "suffix"])
def test_ambiguous_credential_owners_are_refused(monkeypatch, other):
    monkeypatch.setenv(NAME, KEY)
    monkeypatch.setenv("OTHER", other)
    with pytest.raises(ValueError, match="ambiguous") as refused:
        relay.resolve([NAME, "OTHER"])
    assert KEY not in str(refused.value) and other not in str(refused.value)


def test_only_named_credentials_are_read_and_missing_is_refused(monkeypatch):
    monkeypatch.setenv("UNRELATED_SECRET", "excluded")
    monkeypatch.setenv(NAME, "abcdefgh")
    assert seal.secrets() == {}
    assert relay.resolve([NAME]) == seal.secrets([NAME]) == {NAME: "abcdefgh"}
    monkeypatch.delenv(NAME)
    for invalid in (NAME, "$NAME", "CHP_KEY", "trial-key-literal"):
        with pytest.raises(ValueError):
            relay.resolve([invalid])


def test_redaction_inventory_covers_quoted_binary_url_and_member_paths(monkeypatch, tmp_path):
    value = 'canary"漢字-789'
    url = "http://user:another%2Dcredential@localhost:8080"
    monkeypatch.setenv(NAME, value)
    monkeypatch.setenv("ROUTE", url)
    values = relay.resolve([NAME, "ROUTE"])
    folder = tmp_path / "native" / value
    folder.mkdir(parents=True)
    (folder / "another-credential").write_bytes(b"\x00" + value.encode())
    (tmp_path / "host.log").write_text("\n".join([url, "user:another%2Dcredential", "another%2Dcredential", "another-credential", json.dumps(value), dialects.canonical(value)]))
    record = TrialRecord(slot=Slot(task="task", arm="treatment", rep=1, order=1), execution_id="trial", plan_sha256="0" * 64, phase="exit", outcome="completed", started_utc="now", wall_ms=1)
    updated = seal.seal(tmp_path, record, values)
    name = f"native/${NAME}"
    assert (tmp_path / name / "$ROUTE").read_bytes() == b"\x00$" + NAME.encode()
    assert (tmp_path / "host.log").read_text().splitlines() == ["$ROUTE"] * 4 + [f'"${NAME}"'] * 2
    assert json.loads((tmp_path / "redactions.json").read_bytes()) == {NAME: ["host.log", name + "/$ROUTE"], "ROUTE": ["host.log", name + "/$ROUTE"]}
    assert updated.redacted == ("host.log", name + "/$ROUTE")
    assert "redactions.json" in json.loads((tmp_path / "seal.json").read_bytes())["files"]
    for path in tmp_path.rglob("*"):
        data = path.name.encode() + (path.read_bytes() if path.is_file() else b"")
        assert b"canary" not in data and b"another" not in data


@pytest.mark.parametrize("url", ["http://192.0.2.1/v1", "http://user:private-reason@127.0.0.1/v1", "https://localhost/v1?api_key=private-reason", "file:///private-reason", "https://localhost/v1/responses"])
def test_invalid_upstream_refused_without_disclosing_the_address(url):
    with pytest.raises(ValueError) as refused:
        relay.check_upstream(Upstream(url=url, dialect=CHAT, model="test", key=NAME))
    assert url not in str(refused.value) and "private-reason" not in str(refused.value)


def test_launch_requires_fresh_consent_and_the_pinned_address(provider, tmp_path):
    from trialkit import Kit

    from candle.chp import archive, run

    plan = Kit(tmp_path / "example").plan
    pinned = provider.upstream().model_copy(update={"url": "sha256:" + dialects.digest(provider.url)})
    experiment = plan.experiment.model_copy(update={"model": pinned})
    plan = plan.model_copy(update={"source": "live", "experiment": experiment})
    with pytest.raises(ValueError, match="--live"):
        run._launch(plan, False, provider.url)
    with pytest.raises(ValueError, match="differs"):
        run._launch(plan, True, provider.url + "/other")
    upstream, values = run._launch(plan, True, provider.url)
    assert values == {NAME: KEY} and upstream == provider.upstream()
    provider.reply(response(stream=True), kind=SSE)
    with Endpoint(None, tmp_path / "wire.jsonl", tmp_path / "bodies", upstream=upstream, values=values) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, stream=True)[0] == 200
    with pytest.raises(ValueError, match="--live"):
        run._launch(plan, False, provider.url)
    assert len(provider.calls) == 1
    provider.private(plan.model_dump_json().encode())
    row = endpoint.records[0]
    bodies = {"bodies/" + p.name: p.read_bytes() for p in (tmp_path / "bodies").iterdir()}
    assert archive._wire(row, bodies, plan).served == row["served"]
    for change in ({"served_model": "other"}, {"requested_model": "different"}, {"served": {**row["served"], "usage": None}}):
        with pytest.raises(archive.ArchiveError):
            archive._wire(row | change, bodies, plan)


def test_partial_usage_and_unknown_model_are_never_filled_in(provider):
    provider.reply(encode({"output": [], "usage": {"output_tokens": 0}}))
    with provider.endpoint(RESPONSES, max_tokens=8) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, RESPONSES)[0] == 200
        assert post(endpoint, RESPONSES)[0] == 403
    first, second = endpoint.records
    assert first["served"]["usage"] == {"output_tokens": 0} and first["served_model"] is None
    assert second["refusal"] == "usage unknown" and len(provider.calls) == 1


@pytest.mark.parametrize("count", [True, -1, 2**63, 2.0, "23"])
def test_invalid_usage_is_no_receipt(provider, count):
    provider.reply(encode({"output": [], "usage": {"total_tokens": count}}))
    with provider.endpoint(RESPONSES) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint, RESPONSES)[0] == 502
    assert "served" not in endpoint.records[0]


def test_midstream_error_and_private_sse_metadata_never_cross(provider):
    comment = f": {ACCOUNT}\nid: {provider.url}\n\n".encode()
    first = event({"type": "response.output_text.delta", "delta": "hello!"})
    error = event({"type": "response.failed", "response": {"error": {"message": f"account-debug {KEY} {provider.url}"}}})
    provider.reply(comment + first + error, kind=SSE)
    with provider.endpoint(RESPONSES) as endpoint:
        endpoint.open_turn(1)
        with pytest.raises(http.client.IncompleteRead) as torn:
            post(endpoint, RESPONSES, True)
        assert torn.value.partial == first
    provider.private(torn.value.partial)
    assert endpoint.records[0]["outcome"] == "dropped" and "served" not in endpoint.records[0]


def test_duplicate_model_selector_never_reaches_the_provider(provider):
    with provider.endpoint() as endpoint:
        endpoint.open_turn(1)
        body = b'{"model":"a","model":"b","messages":[{"role":"user","content":"test"}]}'
        assert endpoint.serve(ROUTE[CHAT], {}, body)[0] == 400
    assert endpoint.records[0]["outcome"] == "fault" and not provider.calls


def test_live_plan_and_run_leave_only_trial_access_in_the_host(provider, tmp_path, monkeypatch):
    from test_plan import FAKE, host, library

    from candle.chp import archive, plan, run

    source = library(tmp_path)
    source.write_bytes(encode(json.loads(source.read_bytes()) | {"model": provider.upstream().model_dump()}))
    provider.root = tmp_path / "archive"
    command = host(tmp_path)
    instrumented = FAKE.replace("mode = sys.argv[1]", f'assert "{NAME}" not in os.environ and "CHP_UPSTREAM_URL" not in os.environ\nmode = sys.argv[1]')
    instrumented = instrumented.replace("self.model=model", 'assert model.key and model.base_url.startswith("http://127.0.0.1:") and model.name=="scripted"\n        self.model=model')
    instrumented = instrumented.replace("self.grant=grant", 'assert model.key.startswith("chp-")\n        self.grant=grant')
    assert all(check in instrumented for check in ("CHP_UPSTREAM_URL", "model.base_url.startswith", "model.key.startswith"))
    (tmp_path / "fake.py").write_text(instrumented)
    monkeypatch.delenv(NAME)
    frozen = plan.plan(source, command, provider.root, timeout=5)
    assert frozen.source == "live" and frozen.experiment.model.url == "sha256:" + dialects.digest(provider.url)
    monkeypatch.setenv("CHP_UPSTREAM_URL", provider.url)
    with pytest.raises(ValueError, match="missing provider credential"):
        run.run(provider.root, command, live=True)
    monkeypatch.setenv(NAME, KEY)
    with pytest.raises(ValueError, match="--live"):
        run.run(provider.root, command)
    assert not provider.calls
    for _ in range(4):
        provider.reply(response())
    records = run.run(provider.root, command, live=True, timeout=5)
    assert len(records) == 2 and len(provider.calls) == 4
    assert all(headers["authorization"] == "Bearer " + KEY and json.loads(body)["model"] == "chosen" for _, headers, body in provider.calls)
    for record in records:
        assert record.outcome == "completed" and not record.script_faults
        trial = archive.read_trial(provider.root, record.slot)
        assert len(trial.wire) == 2 and all(w.served["usage"]["total_tokens"] == 23 for w in trial.wire)
        sent = [a.frame["args"]["model"] for a in trial.frames if a.frame.get("call") == "open"]
        assert len(sent) == 1 and sent[0]["key"] == "$CHP_KEY"
    provider.private()
    with pytest.raises(ValueError, match="--live"):
        run.run(provider.root, command, resume=True)


def test_cap_sums_measured_totals_across_turns_and_excludes_failures(provider):
    provider.reply(response())
    provider.reply(encode({"error": "wait"}), status=429)
    provider.reply(response())
    with provider.endpoint(max_tokens=46) as endpoint:
        endpoint.open_turn(1)
        assert post(endpoint)[0] == 200
        endpoint.open_turn(2)
        assert [post(endpoint, **{"x-chp-actor": "system:summary"})[0] for _ in range(3)] == [429, 200, 403]
    assert endpoint.records[-1]["refusal"] == "max_tokens" and len(provider.calls) == 3
