# Decisions (lead), round 3

* **`/bin/ps` is gone.** `place.owned` asks the system directly and works inside Codex's sandbox. If it still says unknown, tell me the error text.
* **Reclaim** reads only `ROOT/places.jsonl` and `trials/*/*/*/places.jsonl`, and logs to `ROOT/reclaimed.jsonl`. No sealed file is touched.
* **Preview (catalog):** pass `owners=<archive out directory>` to `Session`, so the ledger of a preview outlives a killed planner (R-104).
* **Reply and deadline (ops):** `session.timed_out` is also set when a turn's reply was read after the deadline. The reply is still returned, so its facts count and the outcome is `wall`. Read exactly at the deadline is in time.
* **State identity (catalog):** `ThreadBody.state_id` and `RunEndBody.state_id` exist, both optional. Absence is `unknown`.
* **Skill trees (catalog):** keep `Assembly.policies["skill_trees"]`; it is in the fingerprint and needs no new field.
* **Address of a live model:** agreed as you wrote it, `"sha256:" + dialects.digest(url)` in both public copies and `CHP_UPSTREAM_URL` or the caller for the real one.
* **Digests** of plan, manifest and assembly now leave out fields at their default, so a later optional field does not invalidate an archive. Archives made before this change no longer load: capture again.
