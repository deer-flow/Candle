# Common brief

Candle (this repository, `src/candle`) runs paired A/B experiments on an agent, seals the evidence and grades it offline.
Today the agent under test can only be DeerFlow, and DeerFlow details are spread through `core/`, `runtime/`, `adapters/` and the task probes.

**The experiment.** Design and prove ONE protocol between Candle and any agent under test (the "host"), such that everything Candle needs from a host goes through it, and core contains no knowledge of a particular host.
Existing standards (ATIF v2.0, OTel GenAI, ACP, A2A, AG-UI, UHP) were surveyed. None covers the needs. Borrow from them freely. A new protocol is allowed.

**What will count as proof**
1. Every need that the current code has of a host is in a ledger, and each entry maps to a protocol element and to an executable check.
2. DeerFlow runs through the protocol and the bundled experiments get the same verdicts and metrics as the present pipeline.
3. A second real agent that shares nothing with DeerFlow or LangGraph (the plan is the Codex CLI binary, driven offline by a scripted model server) runs through the same core code, with no branch on the host name.
4. A host that lies, crashes, hangs, loses records or claims a zero it cannot support is caught.

**Rules**
- Read the real code before you claim anything. Cite `path:line`. Say "not verified" where you did not verify.
- Be concrete: record shapes, state machines, field names. No filler, no praise, no restating this brief.
- Stay in the repository. Write only to the output path you are given. Do not touch git, `src/`, `tests/` or other people's files in `lab/`.
- Do not read other files in `lab/round1/`. Independent work is the point of this round.
- A read-only DeerFlow checkout is at `/Users/congyu/nan/dev/deer-flow` (its extension API: `backend/packages/extension-api/deerflow_extension_api`). Never write there.
- The machine has 8 cores and 8 GB of memory and other agents are working on it. Do not run the test suite.
