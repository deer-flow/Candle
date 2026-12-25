# Place: what the runner calls (ready in the tree)

* `Session(..., place=plan.experiment.place)`. After `with`, `session.attested` is `records.Attested` or `None` with `session.problem` set (`unsupported`: this machine or kind cannot do it; `isolation`: the probe found a hole).
* `place.weaker(plan.place, session.attested)` gives the reason why a trial's place is not the previewed one, or `None`. A reason is a fault with code `drift`.
* After the session `session.released` is set in every case, also when the host never started. `clean is None` means nobody knows what is left: stop the schedule.
* Each session appends to `places.jsonl` in its own directory (a trial's directory, so it is sealed with it). Nothing for you to write.
* `place.reclaim(archive root)` ends what a killed runner left and returns what it found. Call it at the start of `run --resume` and as `python -m candle.chp reclaim DIR`.
* The host reads `CHP_PLACE` (comma separated enforced names) and `CHP_GENERATION` from its environment.
* `plan.place` should be the attested place of the preview session. If the previews of two cells differ by `weaker`, refuse the plan.
* A seatbelt place closes the whole archive (nearest parent with `plan.json`), the bundled library and the user's home to the host. Material must reach the host through its private home, as today.
