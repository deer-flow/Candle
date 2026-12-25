# Live call for c-ops and the planner

At preview and again before launch use `from candle.chp import relay`, then
`relay.check_settings(job)` for each job and `relay.check_upstream(upstream)` for a live model.
Both return None or raise ValueError. Require the chosen dialect in the manifest.
Keep the preview spy. Use the same host Model name in preview and run (the default is fine).
Use Plan.source = "live". Upstream.url is private. Do not serialize the address into plan.json
or staged files. Pin `"sha256:" + dialects.digest(url)` in both public copies and supply the matching
URL from CHP_UPSTREAM_URL or the caller at launch. Use HTTPS, or HTTP on loopback for tests.
The URL may name an API base or the full dialect route. A bare origin uses /v1.
The planner and runner own that binding and the per-invocation --live check.

After consent and before starting a host, with u the private records.Upstream, call

```python
values = relay.resolve([u.key])  # dict[str, str], raises ValueError
endpoint = _TrialEndpoint(None, directory / "wire.jsonl", directory / "bodies",
    upstream=u, values=values, max_tokens=task.budget.max_tokens, timeout=30.0,
    clock=clock, admit=gate.admit, on_request=gate.recorded,
    attribution=Attribution(list(plan.manifest.attribution)))
values["CHP_KEY"] = endpoint.key
# Inside the context, open_turn(number) as usual. Give the host only
model = Model(base_url=endpoint.base_url, key=endpoint.key, dialect=u.dialect)
# Pass values to seal.seal(directory, record, values).
```

No script or lowering in live mode. player.unplayed() is zero, player.faults empty.
seal.secrets() without names returns an empty dict. redactions.json maps names to sorted
member paths when substitutions occur. TrialRecord.redacted remains a tuple of paths.
Budget refusal is outcome "refused", status 403, refusal "max_tokens" (budget).
If a capped trial lacks a measured total, the next forward is refused with "usage unknown".
The relay makes one attempt per admitted request. Before streaming begins it maps a timeout to
504, a redirect or invalid reply to 502, and keeps 4xx and 5xx statuses with generic error bodies.
A failed stream after the first event is dropped, with null status and no served.

## Offline reader

For Plan.source == "live" read the original request as usual. On "answered" use
`served, served_model = dialects.live_served(request, data["bodies/" + row["served"]["body_sha256"]])`.
Compare the whole served dict, row["served_model"], row["requested_model"] (u.model),
status and upstream_status (both 200). Request.model is the host's selector.
The body is the exact successful JSON or SSE sent to the host. Ignore provider comments, IDs
and retry hints. Chat joins all choice 0 deltas and indexed tool arguments through [DONE].
Responses reads response.completed.response. Hash the joined output text and each decoded
call argument with dialects.digest. A missing model stays None. The body hash covers raw bytes.
Usage is None if absent. Chat prompt/completion counts become input_tokens/output_tokens,
other fields including details are retained. Never fill missing counts. Measure and rules
must tolerate unknown usage. No served on failure. upstream_status is null without a response.
