"""Runs the procedure. Code decides what is allowed; the decider picks within it."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .context import ContextGraph, QuoteRequest, User, assemble
from .decider import Decider, Option
from .knowledge import KnowledgeGraph
from .live import LiveFact, LiveGateway
from .procedure import Procedure
from .quotes import QuoteStore
from .trace import TraceLog


@dataclass
class Run:
    request: QuoteRequest
    user: User
    context: ContextGraph
    state: str
    selected: str
    reason: str = ""
    options: list[Option] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)


class Agent:
    def __init__(self, graph: KnowledgeGraph, live: LiveGateway, procedure: Procedure,
                 decider: Decider, traces: TraceLog, quotes: QuoteStore):
        self.graph, self.live, self.procedure = graph, live, procedure
        self.decider, self.traces, self.quotes = decider, traces, quotes

    def run(self, request: QuoteRequest, user: User) -> Run:
        scope = self.procedure.context
        context = assemble(request, user, self.graph, self.live, scope.relationships, scope.max_hops)
        run = Run(request, user, context, self.procedure.initial, context.product_id)
        # A step limit stops a badly edited procedure from looping for ever.
        for _ in range(len(self.procedure.states) * 2):
            state = self.procedure.states[run.state]
            if state.terminal:
                break
            outcome, run.reason = getattr(self, f"_{state.action}")(run)
            run.steps.append({"state": run.state, "outcome": outcome, "reason": run.reason})
            run.state = state.next[outcome]
        else:
            raise RuntimeError("procedure did not reach a terminal state")
        self._trace("run", run)
        return run

    def approve(self, run: Run, approver: User) -> tuple[dict, bool]:
        """Human gate. Live facts are read again because they may have moved."""
        if run.state != "awaiting_approval":
            raise ValueError(f"cannot approve a run in state {run.state}")
        if not approver.can_approve or run.context.branch_id not in approver.branches:
            raise PermissionError(f"{approver.id} may not approve this quote")
        ctx, sku = run.context, run.selected
        shown = ctx.net_price[sku].value
        stock = self.live.stock(ctx.branch_id, sku)
        price = self.live.net_price(ctx.customer_id, sku)
        if stock.value < ctx.quantity or price.value != shown:
            raise ValueError("stock or price changed since the proposal; run it again")
        if problem := self._policy_problem(ctx, sku, [stock, price]):
            raise ValueError(problem)
        quote, created = self.quotes.create(run.request.request_id, {
            "customer": ctx.customer_id, "branch": ctx.branch_id, "product": sku,
            "requested_product": ctx.product_id, "quantity": ctx.quantity,
            "unit_price": str(shown), "total": str(shown * ctx.quantity),
            "approved_by": approver.id,
        })
        self._trace("approval", run, approver=approver.id, created=created)
        return quote, created

    # Actions: each returns (outcome, reason).

    def _check_stock(self, run: Run):
        have = run.context.stock[run.context.product_id].value
        text = f"{have} in stock, {run.context.quantity} requested"
        return ("in_stock" if have >= run.context.quantity else "short"), text

    def _find_substitutes(self, run: Run):
        ctx = run.context
        run.options = [
            Option(product_id=sku, name=ctx.nodes[sku].props["name"],
                   net_price=str(ctx.net_price[sku].value), stock=int(ctx.stock[sku].value),
                   attributes=ctx.nodes[sku].props)
            for sku in ctx.substitutes()
            # Offer only what policy allows, without telling the decider why others are missing.
            if ctx.stock[sku].value >= ctx.quantity
            and not self._policy_problem(ctx, sku, [ctx.stock[sku], ctx.net_price[sku]])
        ]
        if not run.options:
            return "none", "no substitute passes the stock and policy checks"
        return "found", f"{len(run.options)} substitute(s) pass the stock and policy checks"

    def _choose_substitute(self, run: Run):
        requested = run.context.nodes[run.context.product_id]
        try:
            decision = self.decider.choose(
                {"product_id": requested.id, **requested.props}, run.options)
        except Exception as error:  # an unavailable model hands over to a person
            return "declined", f"decider failed: {type(error).__name__}"
        if decision.choice is None:
            return "declined", decision.reason
        # Never trust the choice: it must be one of the options offered.
        if decision.choice not in {o.product_id for o in run.options}:
            return "declined", f"decider returned an option not offered: {decision.choice!r}"
        run.selected = decision.choice
        return "chosen", decision.reason

    def _check_policy(self, run: Run):
        ctx, sku = run.context, run.selected
        problem = self._policy_problem(ctx, sku, [ctx.stock[sku], ctx.net_price[sku]])
        return ("fail", problem) if problem else ("pass", "within policy")

    def _policy_problem(self, ctx: ContextGraph, sku: str, facts: list[LiveFact]) -> str | None:
        policy = self.procedure.policy
        cost, credit = self.live.unit_cost(sku), self.live.credit_available(ctx.customer_id)
        price, original = ctx.net_price[sku].value, ctx.net_price[ctx.product_id].value
        if any(f.age_seconds() > policy.max_live_age_seconds for f in [*facts, cost, credit]):
            return "live data is too old"
        if price <= 0:
            return "price is not positive"
        if (price - cost.value) / price < policy.min_margin:
            return "margin below policy"
        if price > original * (Decimal(1) + policy.max_price_uplift):
            return "substitute price uplift above policy"
        if price * ctx.quantity > credit.value:
            return "available credit exceeded"
        return None

    def _trace(self, event: str, run: Run, **extra) -> None:
        self.traces.write({
            "event": event, "at": datetime.now(timezone.utc).isoformat(),
            "request": run.request.model_dump(), "user": run.user.id,
            "procedure": f"{self.procedure.name}@{self.procedure.version}",
            "state": run.state, "selected": run.selected, "reason": run.reason,
            "steps": run.steps, "context": run.context.model_dump(mode="json"), **extra,
        })
