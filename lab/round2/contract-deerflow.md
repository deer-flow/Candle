# DeerFlow and CHP/1

## Open question about compaction

One committed rewrite can take several model calls. Please add an optional count of
served calls to PassBody, or allow an ordered group of call stamps per pass. Compare
that group with the endpoint and keep the count unknown when a host cannot show it.
The journal's summary_result.call_count counts passes. It cannot supply the number of chunks.

In /private/tmp/chp-deer-any-compaction-prompt.17ccelss/trials/compact-once/control/1
the 20,188-character second answer makes DeerFlow split the source. Wire requests 3
and 4 have different inputs and different system:compaction stamps. The second carries
the first summary plus the remaining history. Turn 3 has one summary_result and one
compaction callback. The verifier reports rewrites.calls conflict and the initial
single-call probe raises Missing. The adapter preserves both calls and the one rewrite.

## Decisions used

- Old model_requests.v1 holds rendered text hashes and no call stamp. As decided in
  contract-decisions.md these survive as deerflow.model_requests/1 notes.
- InputSanitizationMiddleware frames user messages on the request copy. The adapter
  reports the framed digest with an Edit pointing to the original from FramedUserText.
  The history rule now follows this edge. Both compaction-single arms passed in
  /private/tmp/chp-deer-compaction-observation.o_qhc6uo.
- context.compaction.at_messages enables summarization and defaults to keeping one.
  tools.output_limit sets read_file's character cap. Handle.ref uses logical paths.
- Loaded.tree_sha256 hashes the path-to-digest map relative to deerflow/. Only the
  patched job knows its changed paths. The runner compares arms. The library's
  refreshed 9171 hunk headers replayed against 2d352bcc.
