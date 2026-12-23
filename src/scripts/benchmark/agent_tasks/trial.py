"""Preserve the worker command used by both trial and assembly subprocesses."""

from candle.runtime.trial import main

if __name__ == "__main__":
    raise SystemExit(main())
else:
    # Only Python callers of the former trial module need parent-side APIs.
    from candle.core.run import run_experiment, schedule, trial_progress
    from candle.core.spec import SCRIPTS_DIR, script_path
    from candle.runtime.process import run_trial

    __all__ = ["SCRIPTS_DIR", "main", "run_experiment", "run_trial", "schedule", "script_path", "trial_progress"]
