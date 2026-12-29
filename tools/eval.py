"""Record cumulative, manually assessed workflow outcomes outside the repository."""
import argparse
import json
from pathlib import Path


def summarize(records):
    decided = [r for r in records if r["outcome"] in ("first", "reworked", "abandoned")]
    accepted = [r for r in decided if r["outcome"] != "abandoned"]
    count = len(accepted)
    covered = all(r.get("tokens") is not None for r in decided)
    return {"accepted": count, "decided": len(decided), "pending": len(records) - len(decided),
            "first_pass": sum(r["outcome"] == "first" for r in accepted),
            "minutes_per_accepted": sum(r["minutes"] for r in decided) / count if count else None,
            "tokens_per_accepted": (sum(r["tokens"] for r in decided) / count
                                    if count and covered else None)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--ticket")
    parser.add_argument("--outcome", choices=["first", "reworked", "abandoned", "open", "blocked"])
    parser.add_argument("--minutes", type=int)
    parser.add_argument("--tokens", type=int)
    args = parser.parse_args()
    data = json.loads(args.file.read_text()) if args.file.exists() else {}
    if args.ticket:
        if not args.outcome or args.minutes is None or min(args.minutes, args.tokens or 0) < 0:
            parser.error("Supply outcome and nonnegative cumulative minutes and optional tokens")
        data[args.ticket] = {"outcome": args.outcome, "minutes": args.minutes, "tokens": args.tokens}
        args.file.write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(summarize(list(data.values())), indent=2))


if __name__ == "__main__":
    main()
