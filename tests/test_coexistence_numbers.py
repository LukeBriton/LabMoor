"""Cross-version comparison must not hide unrelated MCP contract drift."""

import json
import runpy
from copy import deepcopy
from pathlib import Path

import pytest

from labmoor.agent import menus

TOOL = Path(__file__).resolve().parents[1] / "tools" / "check-coexistence.py"
require_compatible = runpy.run_path(str(TOOL))["require_compatible"]
FILES = "labmoor_list_artifacts"
SYNC = "labmoor_list_sync_tasks"
COUNT = dict(type="integer", minimum=0, maximum=2**53 - 1)


def fields(tool):
    return tool["outputSchema"]["properties"]["items"]["items"]["properties"]


def by_name(rows):
    return {row["name"]: row for row in rows}


def catalog(rows):
    return {t["name"]: [t["inputSchema"], t["outputSchema"]] for t in rows}


@pytest.fixture
def pair():
    scope = dict(hosts=True, projects=True, runs=True, logs=True, metrics=True, prepare=True)
    current = json.loads(json.dumps(menus.definitions({**scope, "request": True})))
    prior = deepcopy(current)
    old = by_name(prior)
    old[FILES]["description"] = (
        "Numbered outputs including logs and checkpoints. Verified means recorded local completion."
    )
    old[SYNC]["description"] = (
        "Read local sync intent and progress totals for selected Runs. This cannot copy files."
    )
    fields(old[FILES])["bytes"] = dict(anyOf=[deepcopy(COUNT), dict(type="null")])
    progress = fields(old[SYNC])["progress"]
    progress["properties"]["pending_bytes"] = deepcopy(COUNT)
    progress["required"][-3:] = ["pending_bytes", "unknown_sizes", "complete"]
    return prior, current


def test_exact_extension_only_in_candidate_direction_and_does_not_mutate(pair):
    original = deepcopy(pair)
    for prior, current in (pair, tuple(map(catalog, pair))):
        require_compatible(prior, prior)
        require_compatible(current, current)
        require_compatible(prior, current)
        with pytest.raises(AssertionError):
            require_compatible(current, prior)
    assert original == pair


@pytest.mark.parametrize(
    "change",
    [
        "file_pattern",
        "total_digits",
        "missing_null",
        "count_limit",
        "count_type",
        "wrong_field",
        "partial",
        "required",
        "order",
        "input",
        "other_tool",
    ],
)
def test_unrelated_or_partial_schema_change_still_fails(pair, change):
    prior, current = pair
    new = by_name(current)
    item = fields(new[FILES])
    options = item["bytes"]["anyOf"]
    progress = fields(new[SYNC])["progress"]
    props = progress["properties"]
    if change == "file_pattern":
        options[1]["pattern"] = "^[0-9]{16,19}$"
    elif change == "total_digits":
        props["pending_bytes"]["anyOf"][1]["maxLength"] = 21
    elif change == "missing_null":
        options.pop()
    elif change == "count_limit":
        options[0]["maximum"] += 1
    elif change == "count_type":
        props["pending_bytes"]["anyOf"][0]["minimum"] = False
    elif change == "wrong_field":
        props["verified_bytes"] = props["pending_bytes"]
    elif change == "partial":
        item["bytes"] = fields(by_name(prior)[FILES])["bytes"]
    elif change == "required":
        progress["required"].remove("pending_bytes")
    elif change == "order":
        progress["required"].reverse()
    elif change == "input":
        new[FILES]["inputSchema"]["properties"]["limit"]["maximum"] += 1
    elif change == "other_tool":
        new["labmoor_get_attempt"]["outputSchema"]["additionalProperties"] = True
    else:
        pytest.fail(change)
    with pytest.raises(AssertionError):
        require_compatible(prior, current)
    with pytest.raises(AssertionError):
        require_compatible(catalog(prior), catalog(current))


@pytest.mark.parametrize("change", ["description", "annotation", "tool_order", "removal"])
def test_live_menu_comparison_includes_metadata_and_order(pair, change):
    prior, current = pair
    tool = by_name(current)[SYNC]
    if change == "description":
        tool["description"] += " Extra."
    elif change == "annotation":
        tool["annotations"]["readOnlyHint"] = 1
    elif change == "tool_order":
        current.reverse()
    else:
        current.remove(tool)
    with pytest.raises(AssertionError):
        require_compatible(prior, current)


def test_preexisting_budget_exceptions_are_still_exact():
    old = dict(
        cpu=dict(type="integer", minimum=1, maximum=2),
        memory_mib=dict(type="integer", minimum=64, maximum=8192),
        seconds=dict(type="integer", minimum=1, maximum=7200),
    )
    new = dict(old, cpu=dict(old["cpu"], maximum=2**20), seconds=deepcopy(COUNT))
    require_compatible(old, new)
    for seconds in (dict(COUNT, minimum=False), dict(COUNT, maximum=2**53)):
        with pytest.raises(AssertionError):
            require_compatible(old, dict(new, seconds=seconds))
