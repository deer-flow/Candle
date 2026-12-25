"""DeerFlow integration. Import host dependencies only inside the target environment.

Where DeerFlow takes a tool result, behind the neutral text of the evidence contract:

- The journal records what ``on_tool_end`` reports, before middleware processes
  it. That includes validation errors ``str_replace`` handles itself. Without
  that callback it can recover the result from a model request (``ls`` with no
  path) or from the root graph output (``ask_clarification``).
- TOOL_RAW lies inside the outer middleware. Calls that middleware refuses never
  reach it. The tool node answers invalid arguments and unknown tools inside it,
  and so does the middleware that answers ``ask_clarification``.
- TOOL_VISIBLE lies outside every middleware. A later model request may wrap the
  result once more in a JSON envelope.

The ``test_position_*`` tests check these statements on the real host.
"""
