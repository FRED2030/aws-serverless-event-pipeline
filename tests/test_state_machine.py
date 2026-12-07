"""Static checks on the state machine definition, so a broken ASL file fails in CI, not at deploy."""

import json
import re
from pathlib import Path

import pytest

from eventflow import risk

ASL = Path(__file__).resolve().parents[1] / "infra" / "statemachine" / "order-workflow.asl.json"


@pytest.fixture(scope="module")
def definition():
    text = ASL.read_text()
    assert set(re.findall(r"\$\{(\w+)\}", text)) == {"risk_function_arn", "table_name"}
    text = text.replace("${risk_function_arn}", "arn:aws:lambda:eu-west-1:123456789012:function:risk")
    return json.loads(text.replace("${table_name}", "orders"))


def targets(state):
    nxt = [state.get("Next"), state.get("Default")]
    nxt += [c["Next"] for c in state.get("Choices", []) + state.get("Catch", [])]
    return {n for n in nxt if n}


def test_every_transition_points_to_a_real_state(definition):
    states = definition["States"]
    assert definition["StartAt"] in states
    for name, state in states.items():
        assert targets(state) <= states.keys(), name
        assert state.get("End") or state["Type"] in {"Choice", "Fail", "Succeed"} or "Next" in state, name


def test_every_state_is_reachable(definition):
    states, seen, todo = definition["States"], set(), [definition["StartAt"]]
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(targets(states[name]))
    assert seen == states.keys()


def test_risk_step_retries_the_errors_the_function_raises(definition):
    check = definition["States"]["CheckRisk"]
    retried = {e for r in check["Retry"] for e in r["ErrorEquals"]}
    assert risk.TransientRiskServiceError.__name__ in retried
    assert check["Catch"][0]["Next"] == "MarkFailed"


def test_every_outcome_records_a_status(definition):
    statuses = {
        s["Parameters"]["ExpressionAttributeValues"][":status"]["S"]
        for s in definition["States"].values()
        if s.get("Resource") == "arn:aws:states:::dynamodb:updateItem"
    }
    assert statuses == {"APPROVED", "REJECTED", "FAILED"}
