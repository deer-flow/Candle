# Library assumptions

- Expose the count of system messages on WireRequest. Only joined text is available, so system_blocks is unknown unless the verifier supplies the count.
- Specify Handle.ref as a logical path for a file (inputs/note.txt). Require the original full path when exposing native references. No extension is needed for a handle that already has tool and ref.
- Specify that context.compaction.at_messages enables the trigger and preserves the current request (keep one). The bundled observation needs a five-message threshold and retains the current request. The alternative at_tokens is measured in served tokens.
- Task markers and summary.markers use identical names and literals. The original summary receipt counts only instructions before history, so the task identifies the boundary on the wire.

Resolved during build. WireRequest.system_parts supplies the count. Handle.ref is logical. SPEC §11 fixes the trigger semantics. The two stale 9171 hunk headers in the library patch were shifted by one line and plan._replay now passes on the pinned checkout.

The first it1/codex/any-compaction-prompt capture shows the original environment and first user message swapping order in the next main request. The rewrite has actor system:compaction. The history rule currently conflicts. The portable probe keeps the full wire need so that an unexplained reorder is not ignored.
