# Runner contract notes

SPEC §11 resolved the clock, layout, selection, retranslation, lever and digest questions.
The runner uses seconds for wire.at and milliseconds from the same origin for arrivals and turns.
A translate refusal with code unsupported is recorded. Offline verification can report unknown.

- Define SourcePatch.patch relative to Grant.drop (home/in). Job.material values are staged-relative in plan.json and absolute private copies in preview and open.
- State that Manifest.build must include dependency pins for source experiments. The runner checks the entire manifest and Loaded.settings_sha256. There is no separate dependency field.
- Specify Loaded.unloaded relative to each arm's base. Only the patched arm has changed files against that base.
- Endpoint.on_request misses GET and rejected traffic. A preview listener therefore rejects on any connection. The trial endpoint tracks active handlers until shutdown.
- Pin plan.sha256 beside plan.json to detect accidental edits across CLI invocations. This is a local checksum, not authentication.
- API plan.plan(experiment, host, out) returns Plan. run.run(archive, host) returns a tuple of TrialRecord. The command can be a string or a sequence.
