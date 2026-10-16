"""Local-only plan import and state inspection; it never creates Telegram cards."""
import argparse
import json
from pathlib import Path

from approvals import ApprovalError, ApprovalStore


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True, help="Target Hermes profile home")
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import")
    imp.add_argument("file", type=Path)
    sub.add_parser("list")
    show = sub.add_parser("show")
    show.add_argument("plan_id")
    sub.add_parser("audit")
    args = parser.parse_args()
    store = ApprovalStore(args.home)
    try:
        if args.command == "import":
            raw = args.file.read_text(encoding="utf-8")
            item = json.loads(raw)  # Data only; no evaluation or command execution.
            result = store.import_plan(item)
        elif args.command == "list":
            result = store.list_plans()
        elif args.command == "show":
            result = store.get_plan(args.plan_id)
        else:
            result = store.audit()
    except (OSError, json.JSONDecodeError, ApprovalError):
        raise SystemExit("approval state unavailable or input invalid")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
