"""Layer 4: a versioned state machine, validated when it is loaded."""
from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, model_validator

# Every action and the outcomes its code can return.
ACTIONS = {
    "check_stock": {"in_stock", "short"},
    "find_substitutes": {"found", "none"},
    "choose_substitute": {"chosen", "declined"},
    "check_policy": {"pass", "fail"},
}


class ContextScope(BaseModel):
    max_hops: int
    relationships: set[str]


class Policy(BaseModel):
    min_margin: Decimal
    max_price_uplift: Decimal
    max_live_age_seconds: int


class State(BaseModel):
    action: str | None = None
    next: dict[str, str] = {}
    terminal: bool = False


class Procedure(BaseModel):
    name: str
    version: int
    context: ContextScope
    policy: Policy
    initial: str
    states: dict[str, State]

    @classmethod
    def load(cls, path: Path) -> "Procedure":
        return cls.model_validate(yaml.safe_load(path.read_text("utf-8")))

    @model_validator(mode="after")
    def _check(self):
        for name, state in self.states.items():
            if state.terminal:
                if state.action or state.next:
                    raise ValueError(f"{name}: a terminal state has no action or next")
                continue
            if state.action not in ACTIONS:
                raise ValueError(f"{name}: unknown action {state.action}")
            if set(state.next) != ACTIONS[state.action]:
                raise ValueError(f"{name}: next must cover exactly {sorted(ACTIONS[state.action])}")
            for target in state.next.values():
                if target not in self.states:
                    raise ValueError(f"{name}: unknown state {target}")
        if self.initial not in self.states:
            raise ValueError(f"unknown initial state {self.initial}")
        reached, todo = set(), [self.initial]
        while todo:
            name = todo.pop()
            if name not in reached:
                reached.add(name)
                todo.extend(self.states[name].next.values())
        if unreachable := set(self.states) - reached:
            raise ValueError(f"unreachable states: {sorted(unreachable)}")
        return self
