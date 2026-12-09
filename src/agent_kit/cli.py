"""Check an owner intake and build the launch files from it.

Exit codes: 0 done (for `check`: no blockers), 1 blocked (blockers, or a config
the receptionist would refuse), 2 a file or folder could not be read or written.
"""
from __future__ import annotations

import argparse
import sys

from .build import BuildError, build, write_outputs
from .intake import IntakeError, load_intake
from .review import BLOCKER, to_text
from .review import review as run_review

EXIT_OK, EXIT_BLOCKED, EXIT_INVALID = 0, 1, 2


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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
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
