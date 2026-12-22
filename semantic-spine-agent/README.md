# Semantic Spine Agent

A small Python agent that handles one task: quoting a product that may be out of stock. It keeps four things separate, so each can change on its own.

| Layer | Question | Where |
|---|---|---|
| Ontology | What are things? | `config/ontology.yaml`, `ontology.py` |
| Knowledge graph | What is true? | `data/graph.json`, `knowledge.py` |
| Context graph | What matters now? | `context.py`, `live.py` |
| Procedural graph | What comes next? | `config/quote_procedure.yaml`, `procedure.py` |
| Agent | Choose and act | `agent.py`, `decider.py` |
| Traces | What happened? | `trace.py`, `out/traces.jsonl` |

All data is invented.

## Run it

Python 3.11 or later:

```bash
cd semantic-spine-agent
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest

semantic-spine quote --id R1 --customer northwind --product "16a breaker" --quantity 50 --approve
semantic-spine traces
```

This runs offline with a rule that picks the cheapest option. In the sample data that is a curve D breaker, although the request was for curve C: the rule can't see that they differ, which is the judgement the model is there for. To let Claude choose instead:

```bash
pip install -e ".[claude]"
export ANTHROPIC_API_KEY=...
semantic-spine quote --id R2 --customer northwind --product "16a breaker" --quantity 50 --decider claude
```

Set `SPINE_MODEL` to use another model.

## Procedure

```mermaid
flowchart LR
  S[check_stock] -->|in stock| P[check_policy]
  S -->|short| F[find_substitutes]
  F -->|found| C[choose_substitute]
  F -->|none| E[escalated]
  C -->|chosen| P
  C -->|declined| E
  P -->|pass| A[awaiting_approval]
  P -->|fail| E
```

## Rules the design enforces

- **The model makes one decision.** It picks a substitute from a closed list or declines. Any other answer, or a failed call, goes to a person.
- **Policy is code.** Margin, price uplift, credit and data age are checked outside the model, which never sees cost, margin or credit.
- **Context is scoped.** Only the relationship types and hops listed in the procedure are followed, and branch access is checked first.
- **Writes need approval.** Stock, price and policy are checked again at approval. The request id is the idempotency key.
- **Traces don't change anything by themselves.** Review them, add a test, then edit the facts or the procedure.

## Moving to real systems

| Sample | Replace with |
|---|---|
| `KnowledgeGraph` | Node and edge tables in your warehouse |
| `SampleGateway` | Stock, price, cost and credit calls through your API gateway |
| `User` | Claims from your identity provider |
| `QuoteStore` | A database with a unique key on the request id |
| `TraceLog` | Your logging platform, with access control: traces contain prices |

The demo users and `--approve` flag stand in for real sign-in and approval. This is an example, not production code.
