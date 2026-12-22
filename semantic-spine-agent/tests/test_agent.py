import copy
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from semantic_spine.cli import build, main
from semantic_spine.context import QuoteRequest, User
from semantic_spine.decider import ClaudeDecider, Decision, RuleDecider
from semantic_spine.knowledge import Edge, KnowledgeGraph, ResolutionError
from semantic_spine.ontology import Ontology
from semantic_spine.procedure import Procedure

ROOT = Path(__file__).parent.parent
REP = User(id="rep", branches={"BR-10"})
BOSS = User(id="boss", branches={"BR-10"}, can_approve=True)


class Fixed:
    def __init__(self, choice):
        self.choice = choice

    def choose(self, requested, options):
        return Decision(choice=self.choice, reason="fixed")


def make(tmp_path, decider=None):
    return build(ROOT, tmp_path, decider or RuleDecider())


def req(product="MCB-16A", quantity=50, customer="northwind", request_id="R1"):
    return QuoteRequest(request_id=request_id, customer=customer, product=product, quantity=quantity)


def test_in_stock_skips_substitution(tmp_path):
    run = make(tmp_path).run(req(quantity=4), REP)
    assert (run.state, run.selected) == ("awaiting_approval", "MCB-16A")
    assert [s["state"] for s in run.steps] == ["check_stock", "check_policy"]


def test_substitute_is_proposed_then_approved_once(tmp_path):
    agent = make(tmp_path, Fixed("MCB-16B"))
    run = agent.run(req(), REP)
    assert (run.state, run.selected) == ("awaiting_approval", "MCB-16B")
    quote, created = agent.approve(run, BOSS)
    assert created and quote["total"] == "420.00"
    assert agent.approve(run, BOSS) == (quote, False)
    assert len(json.loads((tmp_path / "quotes.json").read_text())) == 1


def test_low_margin_option_is_never_offered(tmp_path):
    run = make(tmp_path, Fixed("MCB-16C")).run(req(), REP)
    assert run.state == "escalated" and "not offered" in run.reason
    assert [o.product_id for o in run.options] == ["MCB-16B", "MCB-16D"]


def test_low_margin_on_the_requested_product_escalates(tmp_path):
    agent = make(tmp_path)
    agent.live.data["cost"]["MCB-16A"] = "7.50"
    assert agent.run(req(quantity=4), REP).reason == "margin below policy"


def test_decider_failure_escalates(tmp_path):
    class Broken:
        def choose(self, requested, options):
            raise TimeoutError

    run = make(tmp_path, Broken()).run(req(), REP)
    assert (run.state, run.reason) == ("escalated", "decider failed: TimeoutError")


@pytest.mark.parametrize("choice", ["MCB-16OLD", "INVENTED", None])
def test_choice_outside_the_options_escalates(tmp_path, choice):
    assert make(tmp_path, Fixed(choice)).run(req(), REP).state == "escalated"


def test_no_substitute_escalates(tmp_path):
    run = make(tmp_path).run(req(product="40a rcd", quantity=1), REP)
    assert run.reason == "no substitute passes the stock and policy checks"


def test_credit_limit_escalates(tmp_path):
    agent = make(tmp_path)
    agent.live.data["credit_available"]["CUST-1"] = "10"
    assert agent.run(req(quantity=4), REP).reason == "available credit exceeded"


def test_option_above_price_uplift_is_never_offered(tmp_path):
    agent = make(tmp_path, Fixed("MCB-16B"))
    agent.live.data["price"]["CUST-1"]["MCB-16B"] = "8.81"
    run = agent.run(req(), REP)
    assert run.state == "escalated"
    assert [o.product_id for o in run.options] == ["MCB-16D"]


def test_stale_data_escalates(tmp_path):
    agent = make(tmp_path)
    fresh = agent.live._fact

    def stale(value, source):
        fact = fresh(value, source)
        return fact.model_copy(update={"as_of": fact.as_of - timedelta(hours=1)})

    agent.live._fact = stale
    assert agent.run(req(quantity=4), REP).reason == "live data is too old"


def test_context_is_scoped_and_drops_expired_facts(tmp_path):
    ctx = make(tmp_path).run(req(), REP).context
    assert set(ctx.nodes) == {"CUST-1", "BR-10", "CON-1", "MCB-16A", "MCB-16B", "MCB-16C", "MCB-16D"}


def test_user_cannot_read_another_branch(tmp_path):
    with pytest.raises(PermissionError):
        make(tmp_path).run(req(customer="harbour"), REP)


def test_approval_needs_the_right_person_and_unchanged_facts(tmp_path):
    agent = make(tmp_path, Fixed("MCB-16B"))
    run = agent.run(req(), REP)
    with pytest.raises(PermissionError):
        agent.approve(run, REP)
    agent.live.data["stock"]["BR-10"]["MCB-16B"] = 1
    with pytest.raises(ValueError, match="changed"):
        agent.approve(run, BOSS)
    assert not (tmp_path / "quotes.json").exists()


def test_request_id_cannot_be_reused_for_another_quote(tmp_path):
    agent = make(tmp_path, Fixed("MCB-16B"))
    agent.approve(agent.run(req(), REP), BOSS)
    with pytest.raises(ValueError, match="already used"):
        agent.approve(agent.run(req(quantity=51), REP), BOSS)


def test_unknown_names_are_not_guessed(tmp_path):
    with pytest.raises(ResolutionError):
        make(tmp_path).run(req(product="16A break"), REP)


def test_graph_rejects_edges_outside_the_ontology():
    ontology = Ontology.load(ROOT / "config/ontology.yaml")
    graph = KnowledgeGraph.load(ontology, ROOT / "data/graph.json")
    bad = Edge(source_id="CUST-1", type="SUBSTITUTED_BY", target_id="MCB-16A", source="x")
    with pytest.raises(ValueError):
        KnowledgeGraph(ontology, list(graph.nodes.values()), [bad])


def test_procedure_rejects_unhandled_outcomes():
    raw = yaml.safe_load((ROOT / "config/quote_procedure.yaml").read_text())
    Procedure.model_validate(copy.deepcopy(raw))
    del raw["states"]["check_policy"]["next"]["fail"]
    with pytest.raises(ValueError, match="must cover"):
        Procedure.model_validate(raw)


@pytest.mark.parametrize("content, selected", [
    ([SimpleNamespace(type="tool_use", name="select_option",
                      input={"choice": "MCB-16B", "reason": "same rating"})], "MCB-16B"),
    ([SimpleNamespace(type="text", text="I would pick B")], None),
])
def test_claude_decider_with_a_fake_client(tmp_path, content, selected):
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        return SimpleNamespace(content=content)

    client = SimpleNamespace(messages=SimpleNamespace(create=create))
    run = make(tmp_path, ClaudeDecider(client)).run(req(), REP)
    assert run.state == ("awaiting_approval" if selected else "escalated")
    # Costs, margin and credit never leave the policy code.
    prompt = sent["messages"][0]["content"]
    assert not any(word in prompt for word in ("cost", "margin", "credit", "6.50"))


def test_cli_reports_bad_input(tmp_path, capsys):
    code = main(["--root", str(tmp_path), "quote", "--id", "1", "--customer", "x",
                 "--product", "y", "--quantity", "1"])
    assert code == 1 and "error:" in capsys.readouterr().err
