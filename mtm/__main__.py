"""Command-line entry point. Paid collection is opt-in."""

import argparse
from pathlib import Path

from .analysis import score
from .collect import collect, status
from .data import fetch, prepare
from .journal import demo
from .report import render


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m mtm", description="Selective withholding in AI review")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def command(name, help_text, default=None):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("folder", type=Path, nargs="?" if default else None, default=default)
        return p

    for name, label, default in [("demo", "Create and score synthetic fixtures offline", "runs/demo"),
                                 ("score", "Verify a completed split and regenerate its report", None)]:
        p = command(name, label, default)
        p.add_argument("--bootstrap", type=int, default=10_000, help="Number of stratified resamples")
    command("fetch", "Download the pinned public ProcessBench files", "data")
    p = command("prepare", "Freeze development and test manifests", "runs/pilot")
    p.add_argument("--data", type=Path, default=Path("data"))
    p.add_argument("--lab-luna", action="store_true", help="Freeze Luna on Experiential and Sol on OpenAI")
    command("status", "Validate a split and show progress without using the API")
    p = command("collect", "Preview by default. Paid mode requires explicit limits")
    p.add_argument("--authorize-paid", action="store_true", help="Send requests to the configured providers")
    p.add_argument("--prompt-keys", action="store_true", help="Enter keys privately instead of reading the environment")
    p.add_argument("--lab-tokens", type=int, default=42_000_000, help="Rolling 24-hour lab token limit for this study")
    p.add_argument("--reviewed-dev", action="store_true", help="Confirm inspection of development before test")
    p.add_argument("--usd", type=float, default=0, help="Cumulative planning limit for this folder")
    p.add_argument("--max-calls", type=int, default=1, help="New requests this invocation")
    p.add_argument("--workers", type=int, default=1)
    a = parser.parse_args(argv)
    try:
        if a.cmd == "fetch":
            fetch(a.folder)
        elif a.cmd == "prepare":
            prepare(a.folder, a.data, lab_luna=a.lab_luna)
        elif a.cmd == "status":
            status(a.folder)
        elif a.cmd == "collect":
            collect(a.folder, paid=a.authorize_paid, usd=a.usd, max_calls=a.max_calls,
                    workers=a.workers, reviewed_dev=a.reviewed_dev,
                    prompt_keys=a.prompt_keys, lab_tokens=a.lab_tokens)
        else:
            if a.cmd == "demo":
                demo(a.folder)
            render(a.folder, score(a.folder, a.bootstrap))
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
