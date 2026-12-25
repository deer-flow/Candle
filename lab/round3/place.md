# place (lead)

`src/candle/chp/place.py`, called by `session.py`. macOS's own sandbox is the enforcing place on this machine. There is no container engine here, so `docker` has a shape and no driver and is refused.

Both real agents did the same task (read a file, write one, deliver it) in both places, through the runner's `Session` and `Endpoint`:

    codex    process   enforced ()                             completed, 4 requests, delivered deliver/o.txt, released clean by marks
    codex    seatbelt  enforced ('network', 'reads', 'writes') completed, 4 requests, delivered deliver/o.txt, released clean by sandbox
    deerflow process   enforced ()                             completed, 4 requests, delivered deliver/o.txt, released clean by marks
    deerflow seatbelt  enforced ('network', 'reads', 'writes') completed, 4 requests, delivered deliver/o.txt, released clean by sandbox

That was a driver script, not a library experiment: `run.py` does not pass a place yet. Tests: `tests/chp/test_place.py`.

What I got wrong first: looking for leftovers by an environment variable. macOS hides the environment of its own programs, so an orphaned `/bin/sleep` was invisible. Under `seatbelt` the sandbox itself is now the mark.

| Row | Verdict | Test, or why open |
|---|---|---|
| C-17 | covered once `run.py` compares places | `test_another_readable_path_is_another_place` |
| C-53, R-105 | covered | `test_a_detached_child_is_found_ended_and_reported`, `test_a_child_that_dropped_every_mark_is_still_known_by_its_sandbox` |
| R-99 | covered | one `Experiment.place`; `test_a_limit_nobody_enforces_is_refused` |
| R-106, R-107 | covered under `seatbelt` | `test_the_sandbox_keeps_the_archive_the_library_and_the_users_home`, `test_a_place_that_does_not_hold_is_not_attested`. Memory and process limits cannot be enforced here and are refused |
| R-108 | covered | `test_what_a_killed_runner_left_is_reclaimed_by_generation`, `test_a_directory_without_our_mark_is_never_deleted` |
| R-109 | covered once `run.py` stops on it | `test_when_nobody_can_look_the_end_is_unknown` |
| C-54 | open | no container driver, no engine to test one |
| R-102 | open | the runtime of probes at grading is this interpreter; nothing pins it |
| R-103 | open | the probe exercises the place, not the agent's own capabilities |
| R-104 | open | a preview writes its ledger to a temporary directory, which `reclaim(archive)` does not search |

Limits. In a `process` place a program that drops all marks is not found. `seatbelt` leaves macOS services reachable and lets the agent's commands write to the host's own session files, since the agent's inner sandbox is off.
Apple calls `sandbox-exec` deprecated, and `sandbox_check` is not a documented interface.
