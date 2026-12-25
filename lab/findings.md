# Findings of the lead (each says how it was checked)

F-1. The present "physical" observer is not innermost. `PhysicalObserver` is middleware 34 and `RunInputMiddleware` is 36 in
`$S/base/system-prompt-stability/.../assembly.json`; the latter drops `manage_current_work` from every request without a pending
steer (`run_input_middleware.py:148-154`). `model_requests.v1` therefore lists 13 tools; the bytes of 8 smoke requests list 12.
Not yet seen in one and the same run. A rule "host's model.request vs the wire" must report this, not hide it.

F-2. DeerFlow through the runner-owned endpoint (`chp/endpoint.py`, chat completions) gives the same checks, fields, triage and flags
as the in-process scripted model on smoke. Output tokens are equal. Input tokens are 52 per request lower: the old estimate measures
`json.dumps` of Python content blocks. System text as one block explains 43 of the 52; 9 are unexplained.
Parity rule: replaying one captured input through both metric paths must be exactly equal; fresh runs compare usage with the endpoint ledger.

F-3. Codex CLI 0.177.3 runs offline on a scripted Responses endpoint: tools, resume, compaction, retry, truncation, `compact_prompt`,
`tool_output_token_limit` were each seen on the wire. The `--json` stream does not mention a retry, and has the tool output before truncation.

F-4. `dialects.py` changed after the builders started: `Message.sha256` and `content_digest` (a list of text parts digests as its joined text; use it for
every comparison of message content), and tools of a namespace are named `<namespace>.<tool>` when offered, called and read back.

F-5. Codex ignores an unknown key in `config.toml`. The first integration planned `smoke` on it with `tools.deferred`, which it does not have, and nothing objected.
The adapter now checks the configuration with `--strict-config` in `preview` (no model call) and refuses. Every host needs this test: an unknown setting must be refused.

F-6. When Codex compacts, it writes its injected context anew, after the retained user message instead of before it. No message is lost, the order changes.
The `history` rule must tell the two apart: `kept` (nothing vanished unexplained) and `order` (unchanged, or changed inside a declared rewrite).

F-7. On Codex the text of an activated skill is in the request itself, so activation can be shown at level `independent`. The present pipeline has only the host's event.

F-8. First full pipeline on the real Codex (`plan`, `run`, `grade`, `report`): `any-tool-output-limit` gave control pass / treatment fail on the long file and pass / pass on the short neighbour.

F-9. Codex runs `git ls-remote https://github.com/openai/plugins.git` in the background at start, and that child outlives it. The runner's isolation check caught it (`a child outlived the host`).
A refusing, recording proxy showed `github.com:443` with default features and nothing with `features.plugins = false`; the first request body stayed 38501 bytes. The adapter now sets it.
All Codex trials before this fix made that call, so they were not offline. The protocol has no element for this: outside traffic should be a runner-owned observation (`egress`), like files and processes.

F-10. The reference host's fault `usage-high` was the one lie nothing caught: the old rule has only floors. Decided: the served total of the turn is a ceiling (SPEC section 11). To do in `measure.charges`, after the verifier's builder ends.

F-11. The runner now seals `egress.jsonl` for each trial (both sessions). `tests/chp/test_run_egress.py` drives a host that calls outside; planning uses the same refusing proxy but keeps no record.

F-12. After the two rule changes the compaction pair is scored on the real Codex: 4 of 4 trials, both arms pass on both tasks (before: `evidence_conflict` on the active task).

F-13. macOS hides the environment of its own programs from `ps`, so a marked orphan like `/bin/sleep` was invisible to the leftover check. Under `seatbelt` the sandbox itself is now the mark.

F-14. `killpg` on a group whose only member has exited and is not reaped gives EPERM on macOS. The supervisor then skipped reaping and reported `isolation` with no exit code, about once in many runs. Fixed in `session.py`, with a test that forces the case.

F-15. Same ten trials of the three original experiments, present pipeline against protocol, on DeerFlow 2d352bcc: triage, pass and all 38 check outcomes are equal (`lab/parity.py`). Token metrics differ because the two fake models estimate
differently (for example 30307 against 30251 input tokens). The difference between the arms is equal in every pair. Replaying one capture through both metric paths is exactly equal, 10 of 10.

F-16. The existing suite with real DeerFlow: 839 passed, 1 skipped, 2 failed. Both failures say `fixed host drift`: the runner's source digest changed during the test, because builders were editing `chp/`, which I had just registered as runner code. Alone both pass. To be confirmed on a frozen copy.

F-16, confirmed. On a frozen copy the 346 tests of the run suite give 345 passed, 1 skipped. The two failures were the source changing under the test. All suites now run on frozen copies.

F-17. The attack round. Twelve lies turned a failing control into a scored pass; most used a claim that was next to a verified one and inherited its level. All are closed (section 13 of the spec), with the attacker's own cases as tests.

F-18. The same rules had wronged honest hosts. `tools.calls` was a conflict in 8 real Codex trials, because two facts read from one line of its log counted as unordered. No check asked for that field, so no grade changed.

F-19. The host held the text of every turn from `open` on. The file of a later turn was withheld and its text was not. Found by the ledger audit, in a row marked covered.

F-20. "Covered" had been too generous: of 138 deliberate defects, the named checks missed 54, and eight rows had no proof at all.

F-21. The second attack found eleven more lies that scored, all in the repairs of the first. The common cause: a comparison over a set (all edits with this call id, all amounts of this actor) where one message or one answer had to be compared.

F-22. It also found four honest hosts that were refused. Two were DeerFlow itself: it digests a result stored as a list of parts as a list, and `ModelContentCompatibilityMiddleware` rewrites such a result in the request view without a trail.
No capture had a tool that returns parts, so 38 real archives had not shown it. The adapter now names one text by one digest and declares that edit, from the native records.

F-23. While fixing the order of parallel results I refused an honest control: `before` answers "unknown" for facts of two taps, and I read that as "no". The attacker's control arm caught it. An attack case needs its honest half.
