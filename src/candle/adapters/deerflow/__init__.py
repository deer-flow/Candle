"""DeerFlow integration. Import host dependencies only inside the target environment.

Where DeerFlow takes a tool result, behind the neutral text of the evidence contract:

- A result the journal took from ``on_tool_end`` precedes outer middleware. That
  includes validation errors ``str_replace`` handles itself. A visible lead
  result it did not take there can be recovered from a model request (``ls``
  with no path) or from the root graph output (``ask_clarification``).
- TOOL_RAW lies inside the outer middleware. LangGraph may already have
  normalized the result. For example, it turns a list of strings in a directly
  returned ``ToolMessage`` into one string. Calls that outer middleware
  refuses never reach it. The tool node answers invalid arguments and unknown tools inside it,
  and so does the middleware that answers ``ask_clarification``.
- TOOL_VISIBLE lies outside every middleware. A later model request may wrap the
  result once more in a JSON envelope.

The ``test_position_*`` tests check the named examples on the real host.
"""
