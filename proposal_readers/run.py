"""The readers' stage: before the owner decides a model's proposals, three independent readers
judge each one, and the owner's rule says which pass (``proposal_readers.rule``).

    python -m proposal_readers.run prepare KIND ROUND [--max-words N] [--max-items N]
                                           [--refix-of FIRST_ROUND]
    python -m proposal_readers.run read    KIND ROUND [--route claude|api] [--groups G01 ...]
                                           [--estimate] [--pay] [--sync]
    python -m proposal_readers.run collect KIND ROUND
    python -m proposal_readers.run publish KIND ROUND [--real]
    python -m proposal_readers.run decide  KIND ROUND [--real]
    python -m proposal_readers.run verify  KIND ROUND PAGES_EDITED_BEFORE.json

``KIND``: the kind of proposal (``proposal_readers.kinds``); ``ROUND``: a name of your own, the
round's folder (``proposal_readers.round`` lists its files). In order:

1. ``prepare`` packs the proposals that wait into groups and writes the prompts
   (``proposal_readers.prepare``).
2. ``read`` asks the readers what is still missing (``proposal_readers.read``), through the
   Claude Code command on the machine's own login (``claude``, the default: ``readers.route``) or
   the LLM client (``api``: it costs money, so without ``--pay`` it only estimates).
3. ``collect`` applies the rule and writes the orchestrator's reading files
   (``proposal_readers.collect``).
4. ``publish`` shows the owner the readers' reviews under each proposal on the review site;
   nothing is accepted (``proposal_readers.decide``).
5. ``decide``, once the orchestrator answered: his reviews too, and what passes the rule is
   accepted; a round prepared with ``--refix-of`` is accepted in the corrected version.
6. ``verify`` checks a real decision against a copy of the pages' edited file taken before it.

``publish`` and ``decide`` write nothing without ``--real``. Exit code 1: the command could not
do its work, a review is still missing after ``read``, or ``verify`` found a problem.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from page_engine.runs.page_files import PageFiles, Refused
from proposal_readers.api_route import ApiRoute
from proposal_readers.claude_route import ClaudeRoute
from proposal_readers.collect import collect
from proposal_readers.decide import RoundDecision
from proposal_readers.kind import Kind
from proposal_readers.kinds import KINDS
from proposal_readers.panel import READERS_CONFIG, StageError
from proposal_readers.prepare import prepare
from proposal_readers.read import Reading
from proposal_readers.round import Round
from proposal_readers.routes import Route
from utils.logging_setup import setup_step_logging

ROUTES = (ClaudeRoute.name, ApiRoute.name)


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("a cap is at least 1")
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m proposal_readers.run",
        description="Three readers judge a model's proposals before the owner decides them.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str) -> argparse.ArgumentParser:
        added = commands.add_parser(name, help=text, description=text)
        added.add_argument("kind", choices=sorted(KINDS), help="the kind of proposal")
        added.add_argument("round", help="the round's name (its folder)")
        return added

    prepared = command("prepare", "write a round's groups, items and prompts")
    prepared.add_argument("--max-words", type=_positive, help="words a group holds at most")
    prepared.add_argument("--max-items", type=_positive, help="items a group holds at most")
    prepared.add_argument("--refix-of", metavar="FIRST_ROUND",
                          help="a second reading of the corrected proposals of FIRST_ROUND")
    read = command("read", "ask the readers for the reviews that are missing")
    read.add_argument("--route", choices=ROUTES, default=READERS_CONFIG["route"])
    read.add_argument("--groups", nargs="+", metavar="GROUP", help="these groups only")
    read.add_argument("--estimate", action="store_true", help="say what it takes; no call")
    read.add_argument("--pay", action="store_true", help="make the paid calls of the api route")
    read.add_argument("--sync", action="store_true",
                      help="the api route: call by call instead of by batch (full price)")
    command("collect", "apply the rule and write the orchestrator's reading files")
    for name, text in (("publish", "show the readers' reviews on the review site"),
                       ("decide", "accept what passes the rule")):
        command(name, text).add_argument("--real", action="store_true", help="write (else a dry run)")
    command("verify", "check a real decision").add_argument(
        "before", type=Path, help="the pages' edited file as it was before the decision")
    return parser


def _read(kind: Kind, stage: Round, args: argparse.Namespace, logger: logging.Logger) -> int:
    route: Route = (ApiRoute(logger, batch=not args.sync) if args.route == ApiRoute.name
                    else ClaudeRoute(stage.folder, logger))
    reading = Reading(kind, stage, route, logger, args.groups)
    if args.estimate or route.paid and not args.pay:
        calls = reading.missing()
        for line in route.estimate(calls):
            logger.info(line)
        if args.estimate or not calls:
            return 0
        logger.error(f"the {route.name} route costs money: nothing was asked (--pay asks)")
        return 1
    missing = reading.run(READERS_CONFIG["attempts"])
    if missing:
        logger.error(f"{len(missing)} reviews are still missing (run read again): {missing}")
    return 1 if missing else 0


def _run(args: argparse.Namespace, logger: logging.Logger) -> int:
    kind = KINDS[args.kind]
    stage = Round(kind.rounds, args.round)
    if args.command == "read":
        return _read(kind, stage, args, logger)
    if args.command == "collect":
        collect(kind, stage, logger)
        return 0
    files = PageFiles(logger=logger)
    if args.command == "prepare":
        prepare(kind, stage, files, logger, max_words=args.max_words, max_items=args.max_items,
                refix_of=args.refix_of)
        return 0
    decision = RoundDecision(kind, stage, files, logger)
    if args.command == "verify":
        return 1 if decision.verify(args.before) else 0
    (decision.publish if args.command == "publish" else decision.decide)(args.real)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logger = setup_step_logging(KINDS[args.kind].step)
    try:
        return _run(args, logger)
    except (StageError, Refused) as exc:
        logger.error(f"{args.command} {args.kind} {args.round}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
