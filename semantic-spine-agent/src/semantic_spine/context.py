"""Layer 3: a small subgraph plus live state, assembled for one request."""
from datetime import date

from pydantic import BaseModel, Field

from .knowledge import Edge, KnowledgeGraph, Node
from .live import LiveFact, LiveGateway


class User(BaseModel):
    id: str
    branches: set[str]
    can_approve: bool = False


class QuoteRequest(BaseModel):
    request_id: str = Field(min_length=1)
    customer: str
    product: str
    quantity: int = Field(gt=0)


class ContextGraph(BaseModel):
    customer_id: str
    product_id: str
    branch_id: str
    quantity: int
    nodes: dict[str, Node]
    edges: list[Edge]
    stock: dict[str, LiveFact]
    net_price: dict[str, LiveFact]

    def substitutes(self) -> list[str]:
        """Direct substitutes only: substitution is not assumed to be transitive."""
        return [
            e.target_id for e in self.edges
            if e.type == "SUBSTITUTED_BY" and e.source_id == self.product_id
        ]


def assemble(
    request: QuoteRequest,
    user: User,
    graph: KnowledgeGraph,
    live: LiveGateway,
    relationships: set[str],
    max_hops: int,
) -> ContextGraph:
    customer = graph.resolve("Customer", request.customer)
    product = graph.resolve("Product", request.product)
    today = date.today()

    # Check access before anything about the customer is collected.
    branches = [e.target_id for e in graph.outgoing(customer.id, {"SERVED_BY"}, today)]
    allowed = [b for b in branches if b in user.branches]
    if not allowed:
        raise PermissionError(f"{user.id} has no access to {customer.id}")

    seen, edges = {customer.id, product.id}, []
    frontier = [customer.id, product.id]
    for _ in range(max_hops):
        reached = []
        for node_id in frontier:
            for edge in graph.outgoing(node_id, relationships, today):
                if edge.type == "SERVED_BY" and edge.target_id not in user.branches:
                    continue
                edges.append(edge)
                if edge.target_id not in seen:
                    seen.add(edge.target_id)
                    reached.append(edge.target_id)
        frontier = reached

    context = ContextGraph(
        customer_id=customer.id, product_id=product.id, branch_id=allowed[0],
        quantity=request.quantity, nodes={i: graph.nodes[i] for i in sorted(seen)},
        edges=edges, stock={}, net_price={},
    )
    for sku in [product.id, *context.substitutes()]:
        context.stock[sku] = live.stock(context.branch_id, sku)
        context.net_price[sku] = live.net_price(customer.id, sku)
    return context
