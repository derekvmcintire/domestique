"""Domestique CLI. Run from a Git project, using the installed script's full path."""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from engine import VERSION
from engine.attempts import compare_attempts
from engine.conflicts import fix_conflicts
from engine.merge_preview import preview as preview_merges
from engine.project import configure, discover, doctor, git, read_config, require
from engine.queue import KEY
from engine.report import report
from engine.run import Run
from engine.usage import observation


def publication_flags(group):
    group.add_argument("--draft", action="store_true", help="Publish a draft PR")
    group.add_argument("--ready", action="store_true", help="Publish a PR ready for review")


def parser():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="action", required=True)
    compare = sub.add_parser("compare-attempts", allow_abbrev=False)
    compare.add_argument("--control", type=Path, nargs="+", required=True)
    compare.add_argument("--candidate", type=Path, nargs="+", required=True)
    sub.add_parser("discover")
    setup = sub.add_parser("configure", allow_abbrev=False)
    setup.add_argument("proposal", type=Path)
    setup.add_argument("--replace", action="store_true")
    sub.add_parser("doctor")
    repair = sub.add_parser("fix-conflicts", allow_abbrev=False)
    repair.add_argument("number", type=int)
    repair.add_argument("--publish-reviewed", nargs=2, metavar=("ID", "TREE"))
    merges = sub.add_parser("preview-merges", allow_abbrev=False)
    merges.add_argument("numbers", nargs="+", type=int, help="Explicit GitHub PR numbers")
    merges.add_argument("--after", action="append", default=[], metavar="PR:PREREQUISITE")
    context = sub.add_parser("context", allow_abbrev=False)
    context.add_argument("run")
    material = context.add_mutually_exclusive_group()
    material.add_argument("--temporary", action="store_true", help="Allocate a private read directory")
    material.add_argument("--discard", action="store_true", help="Remove temporary supporting copies")
    walkthrough = sub.add_parser("report", allow_abbrev=False)
    walkthrough.add_argument("subject", nargs="?", help="Ticket key, issue number or run ID")
    walkthrough.add_argument("--ticket", help="Select a ticket within a batch run")
    walkthrough.add_argument("--base", help="Local base ref for an explicit comparison")
    walkthrough.add_argument("--head", help="Local head ref for an explicit comparison")
    format_options = walkthrough.add_mutually_exclusive_group()
    format_options.add_argument("--notes", type=Path, help="Revision-bound review notes in JSON")
    format_options.add_argument("--metadata", action="store_true", help="Preview comparison facts without writes")
    walkthrough.add_argument("--output", type=Path, help="New HTML file outside the repository")
    start = sub.add_parser("start", allow_abbrev=False)
    start.add_argument("ids", nargs="*")
    start.add_argument("--stacked", action="store_true", help="Chain these ordered ticket drafts")
    direct = start.add_mutually_exclusive_group()
    direct.add_argument("--task-stdin", action="store_true", help="Read one direct task from stdin")
    direct.add_argument("--item-stdin", action="store_true", help="Read one selected item as JSON from stdin")
    selection = start.add_mutually_exclusive_group()
    selection.add_argument("--count", type=int)
    selection.add_argument("--until-blocked", action="store_true")
    selection.add_argument("--next", action="store_true")
    mode = start.add_mutually_exclusive_group()
    publication_flags(mode)
    mode.add_argument("--local", action="store_true", help="Keep this run local")
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--estimate", action="store_true", help="Preview scope and estimated usage")
    start.add_argument("--allowance-json", help="Current host allowance observation for this preview")
    start.add_argument("--approve-estimate", action="store_true")
    reuse = start.add_mutually_exclusive_group()
    reuse.add_argument("--resume", action="store_true")
    reuse.add_argument("--revise", action="store_true")
    batch = sub.add_parser("batch", allow_abbrev=False)
    batch.add_argument("--plan", action="store_true", help="Preview a list from stdin without writes")
    batch.add_argument("--estimate", action="store_true")
    batch.add_argument("--allowance-json", help="Current host allowance observation for this preview")
    batch.add_argument("--approve-estimate", action="store_true")
    batch.add_argument("--resume", metavar="RUN", help="Review or reconcile a new list for an existing batch")
    batch.add_argument("--accept-active-changes", action="store_true")
    for name in ("next", "status", "task", "batch-item", "resume-task", "verify", "wait", "skip", "finish",
                 "route-implementation", "record-usage"):
        s = sub.add_parser(name, allow_abbrev=False)
        s.add_argument("run")
        if name == "record-usage":
            s.add_argument("--ticket", required=True)
        if name == "batch-item":
            s.add_argument("--id", help="Read a specific selected item")
        if name == "wait":
            s.add_argument("--need", required=True, choices=("criteria", "data", "decision"))
        if name == "skip":
            s.add_argument("--reason", required=True)
        if name in ("resume-task", "finish"):
            delivery = s.add_mutually_exclusive_group()
            publication_flags(delivery)
            if name == "resume-task":
                delivery.add_argument("--local", action="store_true", help="Keep this run local")
        if name == "finish":
            s.add_argument("--reviewed", required=True, help="File containing acceptance evidence",
                           type=Path)
            s.add_argument("--partial", action="store_true")
            s.add_argument("--review-notes", type=Path, help="Private revision-bound review JSON for delegated work")
        if name == "route-implementation":
            s.add_argument("--risk", required=True, choices=("routine", "high"))
            s.add_argument("--worker-available", action="store_true",
                           help="The host confirmed the configured Codex worker is usable")
            s.add_argument("--no-delegate", action="store_true")
            s.add_argument("--assign", action="store_true", help="Record the review requirement for a worker handoff")
    return p


def preview_allowance(raw, estimate):
    allowance = None
    if raw is not None:
        require(estimate, "Supply an allowance with --estimate")
        allowance = observation(json.loads(raw))
        require(allowance["scope"] == "account", "Expected an account observation")
        now = time.time()
        if not allowance["observed_at"] <= now < min(allowance["reset_at"], allowance["observed_at"] + 300):
            allowance = None
    return allowance


def options(args):
    if args.task_stdin or args.item_stdin:
        require(not (args.ids or args.count is not None or args.until_blocked or args.next
                     or args.resume or args.revise), "Choose a direct task or queue options")
    ids = [("#" + x if x.isdigit() else x.upper()) for x in args.ids]
    require(all(re.fullmatch(rf"(?:{KEY}|#[1-9]\d*)", x) for x in ids), "Invalid ticket ID")
    require(args.count is None or args.count > 0, "--count must be positive")
    require(not ids or not (args.count or args.until_blocked or args.next),
            "Choose named tickets or automatic selection")
    require(not (args.resume or args.revise) or len(ids) == 1, "Resume one named ticket")
    if args.stacked:
        require(len(ids) >= 2 and len(set(ids)) == len(ids) and not (args.resume or args.revise)
                and (args.draft or args.plan or args.estimate), "Stacked work needs ordered distinct tickets and --plan or --draft")
    allowance = preview_allowance(args.allowance_json, args.estimate)
    return {"account_allowance": allowance, "ids": ids, "stacked": args.stacked, "draft": args.draft, "ready": args.ready,
            "plan": args.plan or args.estimate, "estimate": args.estimate,
            "approve_estimate": args.approve_estimate, "revise": args.revise,
            "resume": args.resume or args.revise,
            "limit": None if args.until_blocked else (args.count or len(ids) or 1)}


def selected_item(text):
    try:
        item = json.loads(text)
    except json.JSONDecodeError:
        raise ValueError("Provide a JSON document for --item-stdin") from None
    require(isinstance(item, dict) and set(item) == {"instructions", "reference", "blockers"},
            "Selected item requires instructions, reference and blockers")
    for field in ("instructions", "reference"):
        require(isinstance(item[field], str) and item[field].strip(),
                f"Selected item requires nonempty {field}")
    blockers = item["blockers"]
    require(isinstance(blockers, list) and all(isinstance(value, str) and value.strip()
                                              for value in blockers),
            "Selected item blockers must be a list of text")
    require(not blockers, "Selected item has an unresolved prerequisite")
    return item["instructions"], item["reference"]


def execute(args):
    if args.action == "compare-attempts":
        return compare_attempts(args.control, args.candidate)
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel")).resolve()
    if args.action == "discover":
        return discover(root)
    if args.action == "configure":
        return configure(root, args.proposal, args.replace)
    if args.action == "report":
        return report(root, args)
    cfg = read_config(root)
    if args.action == "fix-conflicts":
        return fix_conflicts(root, cfg, args.number, args.publish_reviewed)
    if args.action == "preview-merges":
        return preview_merges(root, cfg, args.numbers, args.after)
    if args.action in ("start", "resume-task") and cfg.get("default_delivery") == "draft":
        preview_or_stack = args.action == "start" and (args.plan or args.estimate or args.stacked)
        if not (preview_or_stack or args.local or args.ready):
            args.draft = True
    runner = Run(root, cfg)
    if args.action == "doctor":
        return {**doctor(root, cfg), "provider": cfg["provider"],
                "tickets": len(runner.snapshot())}
    if args.action == "start":
        selection = options(args)
        if args.item_stdin:
            require(not sys.stdin.isatty(), "Pipe item JSON to --item-stdin")
            instructions, reference = selected_item(sys.stdin.buffer.read().decode("utf-8"))
            return runner.begin(selection, instructions, reference=reference)
        if args.task_stdin:
            require(not sys.stdin.isatty(), "Pipe task text to --task-stdin")
            return runner.begin(selection, sys.stdin.buffer.read().decode("utf-8"))
        return runner.begin(selection)
    if args.action == "batch":
        require(not sys.stdin.isatty(), "Pipe the selected batch JSON to stdin")
        try:
            items = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("Provide a UTF-8 JSON array of selected items") from None
        require(not args.accept_active_changes or (args.resume and not args.plan),
                "Accept active changes only during reconciliation")
        if args.resume:
            require(re.fullmatch("[0-9a-f]{32}", args.resume), "Invalid run ID")
            runner.load(args.resume)
        require(not args.estimate or not args.resume, "Estimate a new selected batch")
        allowance = preview_allowance(args.allowance_json, args.estimate)
        return runner.prepare_batch(items, plan=args.plan or args.estimate, estimate=args.estimate,
                                    allowance=allowance,
                                    approved=args.approve_estimate, updating=bool(args.resume),
                                    accept_active=args.accept_active_changes)
    require(re.fullmatch("[0-9a-f]{32}", args.run), "Invalid run ID")
    runner.load(args.run)
    if args.action == "record-usage":
        return runner.record_usage(args.ticket, json.load(sys.stdin))
    if args.action == "context":
        return runner.context(temporary=args.temporary, discard=args.discard)
    if args.action == "status":
        return runner.data
    if args.action == "route-implementation":
        return runner.route_implementation(args.risk, args.worker_available, args.no_delegate, args.assign)
    if args.action == "batch-item":
        return runner.batch_item(args.id)
    if args.action == "task":
        return runner.task_record()
    if args.action == "resume-task":
        return runner.resume_task(args.draft, ready=args.ready)
    if args.action == "next":
        return runner.pick()
    if args.action == "wait":
        return runner.wait(args.need)
    if args.action == "skip":
        require(args.reason.strip(), "Give a reason")
        return runner.conclude(args.reason)
    if args.action == "verify":
        return runner.check()
    notes = json.loads(args.review_notes.read_text(encoding="utf-8")) if args.review_notes else None
    return runner.finish(args.reviewed.read_text(), args.draft, args.partial, ready=args.ready, review_notes=notes)


if __name__ == "__main__":
    try:
        result = execute(parser().parse_args())
        print(json.dumps(result, indent=2))
        if isinstance(result, dict) and result.get("passed") is False:
            sys.exit(1)
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(2)
