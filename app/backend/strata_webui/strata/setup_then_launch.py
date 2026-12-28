"""Runs Strata's setup and then `strata launch`, as one process for the launcher (launcher.py, start()).

Hy4.1-Flash (Strata 0.2.43) needs it: `strata launch` refuses to download that model, only Strata's setup does. One
process keeps everything the launcher does with a launch the same: its output, its state, and the cancel, whose signals
go to the whole process group. The steps come as JSON in the first argument: [{"args", "env", "unset", "cwd"}, ...].
Every step but the last must end with exit code 0; the last one replaces this process.
"""

import json
import os
import signal
import subprocess
import sys


def step_env(step: dict) -> dict:
    env = dict(os.environ)
    for key in step.get("unset") or ():
        env.pop(key, None)
    env.update(step.get("env") or {})
    return env


def main(argv: list) -> int:
    steps = json.loads(argv[1])
    stopped = []
    # A handler, not SIG_IGN: exec resets handlers, but the children would inherit an ignored signal and never see the
    # cancel. The child gets the signal itself (same process group) and ends in its own time; then nothing more starts.
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda number, _frame: stopped.append(number))
    for step in steps[:-1]:
        code = subprocess.Popen(step["args"], env=step_env(step), cwd=step.get("cwd")).wait()
        if stopped:
            return 128 + stopped[0]
        if code:
            return code if code > 0 else 128 - code
    last = steps[-1]
    if stopped:
        return 128 + stopped[0]
    if last.get("cwd"):
        os.chdir(last["cwd"])
    os.execve(last["args"][0], last["args"], step_env(last))
    return 1   # not reached


if __name__ == "__main__":
    sys.exit(main(sys.argv))
