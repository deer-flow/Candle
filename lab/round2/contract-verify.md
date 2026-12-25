# Offline verification

SPEC §11 and the updated WireRequest resolved the clock, buffering, translation, layout, system count and tool schema questions.
The offline reader accepts the runner's optional plan.sha256 and checks it when present.
The history rule follows an Edit from a wire copy to its original when the host reported the same message and digest.

Remaining requests for the contract

- Define the field names used in Need.fields. I use rule names for comparisons and body names for projection. A field-restricted read exposes only the named fields.
- Document note_count parameters. I use params.name and integer params.count, default 1.
- Specify the grader digest inputs once for planning and grading. I record the plan's grader_sha256 and compute graded_with_sha256 with the same recipe. A pair requires both identities to match across arms.
- Record hashes for helpers imported by a probe if the probe can import shared Python modules. The current planned digest includes probe.py and hidden files but omits helper code.
