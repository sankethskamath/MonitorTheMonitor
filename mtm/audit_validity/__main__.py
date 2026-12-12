"""Repository-root commands for the audit validity experiment."""

import argparse
import importlib
import sys
from pathlib import Path

from . import audit, study


COMMANDS = {
    "check-luna": "Verify the configured Experiential model via GET only",
    "preview": "Show the two frozen request plans without credentials",
    "validate": "Check input structure or prepare the isolated validation panel",
    "run": "Preview one route. Sending requests requires explicit --collect and opt-ins",
    "status": "Inspect local collection progress and usage",
    "score": "Score a completed stage with paired task resampling",
    "subset": "Describe the independently adjudicated subset",
    "dryrun": "Exercise both routes with simulated replies",
    "history": "Reproduce the archived monitor comparisons",
    "math": "Check the finite assignment and count gate calculations",
}


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(
        prog="python -m mtm.audit_validity",
        description="Audit validity study. Start with preview or validate --prepare.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n".join(f"  {name:<11} {help_text}" for name, help_text in COMMANDS.items()),
    )
    parser.add_argument("command", choices=COMMANDS)
    name = parser.parse_args(args[:1]).command
    sub = argparse.ArgumentParser(prog=f"{parser.prog} {name}", description=COMMANDS[name])
    try:
        if name == "check-luna":
            sub.parse_args(args[1:])
            study.check_luna()
        elif name == "preview":
            sub.add_argument("--through", choices=("start", "core", "forecast", "repeat"), default="start")
            a = sub.parse_args(args[1:])
            data = study.source()
            for route in study.MODELS:
                jobs, plan = audit.make(*data, route)
                study.preview(jobs[:audit.STAGES[a.through]], plan)
        elif name == "status":
            sub.add_argument("--out", type=Path, default=Path("runs/audit_validity"))
            a = sub.parse_args(args[1:])
            for route in study.MODELS:
                study.status(a.out, route)
        elif name == "history":
            from . import history_update
            sub.add_argument("--draws", type=int, default=5000)
            a = sub.parse_args(args[1:])
            study.check(a.draws > 0, "Use a positive number of resamples.")
            rows = history_update.records()
            for m in (1, 2, 3):
                print("Historical monitor", m, flush=True)
                history_update.joint(rows, m, a.draws)
        else:
            module = {"run": "audit", "score": "measure", "math": "math_check"}.get(name, name)
            if name in ("dryrun", "math"):
                sub.parse_args(args[1:])
            previous = sys.argv
            try:
                sys.argv = [sub.prog, *args[1:]]
                importlib.import_module(f".{module}", __package__).main()
            finally:
                sys.argv = previous
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        sub.error(str(exc))


if __name__ == "__main__":
    main()
