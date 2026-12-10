"""Start, check and build an owner intake, and report on calls after launch.

Exit codes: 0 done (for `check`: no blockers), 1 blocked (blockers, or a config
the receptionist would refuse), 2 a file or folder could not be read or written.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .build import BuildError, build, write_outputs
from .intake import IntakeError, load_intake
from .report import ReportError, compute, load_calls, to_json, to_markdown
from .review import BLOCKER, to_text
from .review import review as run_review
from .templates import TEMPLATES, render_template

EXIT_OK, EXIT_BLOCKED, EXIT_INVALID = 0, 1, 2
REPORT_MD, REPORT_JSON = "CALL_REPORT.md", "call_report.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-kit", description=__doc__.splitlines()[0],
        epilog="Exit codes: 0 done (check: no blockers); 1 blocked; 2 a file or folder "
               "could not be read or written.")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="print the readiness review for an intake")
    check.add_argument("intake", help="the owner intake YAML file")

    build_cmd = sub.add_parser("build", help="write the config, scenarios and plan")
    build_cmd.add_argument("intake", help="the owner intake YAML file")
    build_cmd.add_argument("-o", "--out", default="out", help="output folder (default: out)")
    build_cmd.add_argument("--force", action="store_true",
                           help="build even when the review has blockers")

    init = sub.add_parser("init", help="start an intake from an industry template")
    init.add_argument("--template", choices=TEMPLATES, help="the industry to start from")
    init.add_argument("-o", "--out", default="intake.yaml",
                      help="file to write (default: intake.yaml)")
    init.add_argument("--force", action="store_true", help="overwrite an existing file")
    init.add_argument("--list", action="store_true", help="list the templates and exit")

    report = sub.add_parser("report", help="report on the receptionist's call log")
    report.add_argument("--intake", required=True, help="the owner intake YAML file")
    report.add_argument("--calls", required=True, help="the receptionist's call-log JSONL")
    report.add_argument("--phase", type=int, choices=(1, 2, 3),
                        help="check this rollout phase's exit criteria")
    report.add_argument("-o", "--out", default="report",
                        help="output folder (default: report)")
    return parser


def _init(args: argparse.Namespace) -> int:
    if args.list or not args.template:
        print("Templates: " + ", ".join(TEMPLATES))
        return EXIT_OK if args.list else EXIT_INVALID
    out = Path(args.out)
    if out.exists() and not args.force:
        # The file may be an owner's half-finished intake; never lose it silently.
        print(f"{out} already exists; pass --force to overwrite it.", file=sys.stderr)
        return EXIT_INVALID
    try:
        out.write_text(render_template(args.template), encoding="utf-8")
    except OSError as exc:
        print(f"Output error: cannot write {out}: {exc.strerror or exc}", file=sys.stderr)
        return EXIT_INVALID
    print(f"wrote {out}")
    print(f"Every line marked TEMPLATE and every [placeholder] must be confirmed; run "
          f"'agent-kit check {out}' to see what is left.")
    return EXIT_OK


def _report(args: argparse.Namespace) -> int:
    try:
        intake = load_intake(args.intake)
        stats = compute(intake, load_calls(args.calls))
        files = {REPORT_MD: to_markdown(intake, stats, args.phase),
                 REPORT_JSON: to_json(intake, stats, args.phase)}
    except (IntakeError, ReportError) as exc:
        print(f"Report error: {exc}", file=sys.stderr)
        return EXIT_INVALID
    out = Path(args.out)
    try:
        out.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            (out / name).write_text(content, encoding="utf-8")
            print(f"wrote {out / name}")
    except OSError as exc:
        print(f"Output error: cannot write to {out}: {exc.strerror or exc}", file=sys.stderr)
        return EXIT_INVALID
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "init":
        return _init(args)
    if args.command == "report":
        return _report(args)
    try:
        intake = load_intake(args.intake)
    except IntakeError as exc:
        print(f"Intake error: {exc}", file=sys.stderr)
        return EXIT_INVALID
    result = run_review(intake)

    if args.command == "check":
        print(to_text(intake.business.name, result))
        return EXIT_OK if result.ready else EXIT_BLOCKED

    blockers = result.of(BLOCKER)
    if blockers and not args.force:
        # Building anyway would hand the owner a config that fails on day one.
        print(f"Not building: {len(blockers)} blocker(s). Run 'agent-kit check "
              f"{args.intake}' for details, or pass --force.", file=sys.stderr)
        for finding in blockers:
            print(f"  {finding.field}: {finding.message}", file=sys.stderr)
        return EXIT_BLOCKED

    built = build(intake, result)
    missing = built.missing_required()
    if missing:
        # --force overrides the review, not the receptionist's own requirements.
        print(f"Not building, even with --force: {', '.join(missing)} is missing and the "
              "receptionist will not load a config without it.", file=sys.stderr)
        return EXIT_BLOCKED
    try:
        paths = write_outputs(built, args.out)
    except BuildError as exc:
        print(f"Output error: {exc}", file=sys.stderr)
        return EXIT_INVALID
    for path in paths:
        print(f"wrote {path}")
    for note in built.config_notes:
        print(f"note: {note}", file=sys.stderr)
    print(f"{len(built.scenarios)} scenario(s); {len(built.notes)} note(s) on what they "
          "do not cover (see the plan)")
    if blockers:
        print(f"Built with {len(blockers)} open blocker(s) because of --force.",
              file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
