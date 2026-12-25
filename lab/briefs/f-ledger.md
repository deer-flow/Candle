# Fixer: the checks behind the ledger (round 5)

Read `lab/briefs/BUILD.md` and `lab/round4/ledger.md` with its appendices (`lab/round4/ledger/audit.md`, `mutations.md`, `witness.txt`).
The audit is right: a check that passes when the property is broken proves nothing. Repair the checks, not the wording.

You own: new files `tests/chp/test_proof_*.py`, `lab/ledger.json`, `lab/ledger.md`, `tests/chp/test_ledger.py`. Do not edit any other existing test and nothing in `src/`; others are changing both now.
If a source file is wrong, write it into `lab/round5/contract-ledger.md` with a failing example and go on.

1. For each of the 54 comparisons whose edit was missed, and each of the eight covered rows without proof (C-44, C-79, R-15, R-34, R-35, R-38, R-81, R-105), have a check that fails under that edit. Use an existing test if one
   catches it (section 9 of the audit names some), else write a small one. Tests state the need, not the edit: a test of behavior that would also catch a neighbouring mistake.
   Prove it: run each edit again on a private copy under `lab/round5/ledger/` and keep one line per edit (row, edit, node, clean result, edited result). Source lines have moved since the audit; adapt the edits.
2. `check` in the ledger may become a list of node ids. Each must exist. Prefer few.
3. Give each row `proof`: `direct` (the assertions tell the property from its main failure, shown by an edit they catch), `partial` (say in the note which clause is not checked) or `none`. Be as strict as the audit was.
   A `covered` row may not have `none`. If you cannot get a row past `none`, its verdict becomes `open`. Never raise a proof without an edit that was caught.
   Extend `test_ledger.py` to validate this and `ledger.md` to report verdict by proof.
4. R-35: the lead is changing `run.py` so that `open` carries no text of a later turn. Write the test for that: what the host holds before turn two contains neither the text nor the files of turn two. It may fail until that change lands.
5. Rows marked `moved` with no check stay without one, but the note must name who owns the need now.

Your sandbox cannot start seatbelt; mark such tests like the existing ones and say which you did not run. Keep any single command under about a minute; split test runs in parallel parts, at most three at a time.
Report: `lab/round5/ledger.md`, at most 40 lines, with the table verdict by proof before and after.
