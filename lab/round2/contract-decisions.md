# Decisions (lead)
See `lab/SPEC.md` section 11. `WireRequest` gained `system_parts` and `tool_sha256` (both with defaults). `dialects.content_digest` is the one digest of message content.
Legacy `model_requests.v1` records stay `note` facts of the extension `deerflow.model_requests/1`: they hold no message digest or stamp, and none is invented.
