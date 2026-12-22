"""Command line demo on the sample data."""
import argparse
import sys
from pathlib import Path

from .agent import Agent
from .context import QuoteRequest, User
from .decider import ClaudeDecider, RuleDecider
from .knowledge import KnowledgeGraph
from .live import SampleGateway
from .ontology import Ontology
from .procedure import Procedure
from .quotes import QuoteStore
from .trace import TraceLog


def build(root: Path, out: Path, decider) -> Agent:
    ontology = Ontology.load(root / "config/ontology.yaml")
    procedure = Procedure.load(root / "config/quote_procedure.yaml")
    if unknown := procedure.context.relationships - set(ontology.relationships):
        raise ValueError(f"procedure uses unknown relationships: {sorted(unknown)}")
    return Agent(
        KnowledgeGraph.load(ontology, root / "data/graph.json"),
        SampleGateway.load(root / "data/live.json"),
        procedure, decider, TraceLog(out / "traces.jsonl"), QuoteStore(out / "quotes.json"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="semantic-spine")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="folder with config/ and data/")
    commands = parser.add_subparsers(dest="command", required=True)
    quote = commands.add_parser("quote", help="run one quote request")
    quote.add_argument("--id", required=True, help="request id, also the idempotency key")
    quote.add_argument("--customer", required=True)
    quote.add_argument("--product", required=True)
    quote.add_argument("--quantity", required=True, type=int)
    quote.add_argument("--branch", default="BR-10", help="branch the demo user may access")
    quote.add_argument("--decider", choices=["rules", "claude"], default="rules")
    quote.add_argument("--approve", action="store_true", help="approve as the demo manager")
    commands.add_parser("traces", help="count past runs by result")
    args = parser.parse_args(argv)
    out = args.root / "out"

    if args.command == "traces":
        for (state, reason), count in TraceLog(out / "traces.jsonl").summary().most_common():
            print(f"{count:4}  {state}: {reason}")
        return 0
    try:
        decider = ClaudeDecider() if args.decider == "claude" else RuleDecider()
        agent = build(args.root, out, decider)
        request = QuoteRequest(request_id=args.id, customer=args.customer,
                               product=args.product, quantity=args.quantity)
        run = agent.run(request, User(id="demo-rep", branches={args.branch}))
        for step in run.steps:
            print(f"{step['state']:18} {step['outcome']:10} {step['reason']}")
        print(f"=> {run.state}: {run.selected}")
        if args.approve and run.state == "awaiting_approval":
            manager = User(id="demo-manager", branches={args.branch}, can_approve=True)
            saved, created = agent.approve(run, manager)
            print("quote created:" if created else "quote already existed:", saved)
    except (ValueError, PermissionError, OSError, ImportError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
