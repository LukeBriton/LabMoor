"""Template provenance stays with the operator across signed and stdio responses."""

import json
from copy import deepcopy

import pytest
from test_agent_controller import (
    AT,
    DRAFT,
    ENQUEUE,
    HIDDEN,
    PLAN,
    PROJECT,
    health,
    invoke,
    task,
)
from test_agent_controller import endpoint as endpoint
from test_agent_controller_reviews import ASK, plan
from test_agent_controller_service import invoke as receive
from test_agent_controller_service import operator
from test_agent_controller_service import service as service

from labmoor.agent import controller, stdio
from labmoor.controller import REVIEW_SCHEMA, SHARE_SCHEMA, TEMPLATE_SCHEMA, client, identity
from labmoor.private import Problem

LABEL = "私有历史版本"
ROLES = ("read", "prepare", "execute", "submit", "report")


@pytest.mark.parametrize("role", ROLES)
def test_templates_do_not_expand_any_menu(role):
    old = deepcopy(controller.menu(role, schema=REVIEW_SCHEMA))
    new = controller.menu(role, schema=TEMPLATE_SCHEMA)
    if role == "report":
        schema = old[0]["outputSchema"]["properties"]["schema"]
        assert schema["minimum"] == schema["maximum"] == REVIEW_SCHEMA
        schema.update(minimum=TEMPLATE_SCHEMA, maximum=TEMPLATE_SCHEMA)
    assert old == new
    assert "template" not in str(new).lower()


@pytest.mark.parametrize("version", (SHARE_SCHEMA, REVIEW_SCHEMA, TEMPLATE_SCHEMA))
def test_projection_and_private_event_refusal_even_if_service_includes_extra_data(
    endpoint, version
):
    reference = dict(id="8" * 32, digest="9" * 64, head="7" * 64, version=1, name=HIDDEN)
    endpoint.health = health(schema=version, features=["grid-templates-1"], template=reference)
    row = plan(template=reference)
    row["review"]["template"] = reference
    endpoint.values = {
        "plans": dict(items=[row], next=None, template=reference),
        "tasks": dict(items=[task(template=reference)], next=None),
        "draft": dict(plan=row),
        "enqueue": dict(tasks=[task(template=reference)]),
    }
    for action, args in (
        ("health", {}),
        ("plans", {}),
        ("tasks", {}),
        ("draft", DRAFT),
        ("enqueue", ENQUEUE),
    ):
        output = invoke(endpoint, action, args)["structuredContent"]
        assert "template" not in str(output) and reference["id"] not in str(output)
    # Verify a private event cannot survive as UNKNOWN with a valid project and timestamp.
    event = dict(
        seq=8,
        at=AT,
        kind="TEMPLATE_SAVED",
        project=PROJECT,
        state="UPDATED",
        task=None,
        subject=reference["id"],
        evidence=reference["digest"],
    )
    endpoint.values["events"] = dict(items=[event], next=8, more=False)
    assert "NOT_SHARED" in str(invoke(endpoint, "events"))
    endpoint.values["plans"] = Problem("TEMPLATE_DAMAGED", 5)
    assert "LOCAL_UNAVAILABLE" in str(invoke(endpoint, "plans"))


def test_private_fields_never_forwarded_and_schema_change_withholds_results(endpoint):
    endpoint.health = health(schema=TEMPLATE_SCHEMA)
    for action, args in (
        ("plans", dict(plan=PLAN)),
        ("draft", DRAFT),
        ("enqueue", ENQUEUE),
        ("request_review", ASK),
    ):
        assert "INVALID_ARGUMENTS" in str(invoke(endpoint, action, dict(args, template=HIDDEN)))
    assert {action for action, _ in endpoint.calls} == {"health"}
    endpoint.values["plans"] = dict(items=[plan()], next=None)
    endpoint.health = [health(schema=TEMPLATE_SCHEMA), health(schema=REVIEW_SCHEMA)]
    assert "GRANT_DENIED" in str(invoke(endpoint, "plans"))


# Each role has a fresh signed endpoint so this access test stays below its burst ceiling.
@pytest.mark.parametrize("role", ROLES)
def test_signed_and_stdio_delegates_cannot_access_templates_or_replay_operator_receipts(
    service, role
):
    home = service
    operator(home, "pause")
    project = operator(home, "register", name="本机试验")["project"]["id"]
    other = operator(home, "register", name="独立试验")["project"]["id"]

    def issue(role, target=project, **kwargs):
        info = operator(home, "grant", project=target, role=role, seconds=300, **kwargs)["grant"]
        return stdio.Session(home, info["id"], controller_mode=True)

    author = issue("prepare")
    original = receive(author, "draft", request=identity.new_id(), seeds=[1], rates=[20], epochs=1)[
        "structuredContent"
    ]["plan"]
    source = client.call(home, "plans", dict(plan=original["id"]))["items"][0]
    save = dict(
        name=LABEL,
        plan=original["id"],
        digest=original["digest"],
        revision=source["review"]["revision"],
        request=identity.new_id(),
    )
    template = client.call(home, "template-save", save)["template"]
    apply = dict(
        template=template["id"],
        version=1,
        head=template["digest"],
        digest=template["digest"],
        seeds=[19],
        request=identity.new_id(),
    )
    derived = client.call(home, "template-apply", apply)["plan"]
    ref = dict(plan=derived["id"], digest=derived["digest"])
    assert derived["template"]["id"] == template["id"]
    assert operator(home, "approve", **ref)["plan"]["template"] == derived["template"]
    submit = issue("submit", **ref)
    enqueue = dict(**ref, request=identity.new_id())
    queued = receive(submit, "enqueue", **enqueue)["structuredContent"]["tasks"]
    assert len(queued) == 1 and queued[0]["seed"] == 19
    operator(home, "cancel", task=queued[0]["id"])
    report = operator(home, "report-save", tasks=[queued[0]["id"]])["report"]
    if role == "report":
        peer = issue("report", report=report["id"], digest=report["sha256"])
    elif role == "prepare":
        peer = author
    elif role == "submit":
        peer = submit
    else:
        peer = issue(role)
    outsider = issue("read", other)
    assert not receive(outsider, "plans", plan=ref["plan"])["structuredContent"]["items"]
    with pytest.raises(Problem, match="PERMISSION_DENIED"):
        client.call(home, "plans", dict(project=project), grant=outsider.key)

    private = (LABEL, "template", "TEMPLATE_SAVED", template["id"], template["digest"])
    before = client.call(home, "events", dict(limit=50))
    assert sum(row["kind"] == "TEMPLATE_SAVED" for row in before["items"]) == 1
    assert client.call(home, "health", {}, grant=peer.key)["role"] == role
    for action, args in (
        ("templates", dict(template=template["id"])),
        ("template-save", save),
        ("template-apply", apply),
    ):
        with pytest.raises(Problem, match="PERMISSION_DENIED"):
            client.call(home, action, args, grant=peer.key)
        assert "NOT_SHARED" in str(receive(peer, action.replace("-", "_"), **args))

    for action, args in (
        [("health", {}), ("shared-summary", {})]
        if role == "report"
        else [
            ("health", {}),
            ("plans", dict(plan=ref["plan"])),
            ("events", dict(limit=50)),
            ("tasks", {}),
            ("task", dict(task=queued[0]["id"])),
        ]
    ):
        signed = client.call(home, action, args, grant=peer.key)
        reply = receive(peer, action.replace("-", "_"), **args)
        data = reply["structuredContent"]
        assert data == json.loads(reply["content"][0]["text"])
        hidden = (*private, original["id"], original["digest"])
        assert all(token not in str((signed, data)) for token in hidden)
        if action == "plans":
            for payload in (signed, data):
                (plan_row,) = payload["items"]
                assert plan_row["review"]["status"] == "CONSUMED"
                assert plan_row["digest"] == ref["digest"] and plan_row["seeds"] == [19]
    assert client.call(home, "events", dict(limit=50)) == before
    assert client.call(home, "templates", {})["items"] == [template]
    assert client.call(home, "template-apply", apply)["plan"] == derived
    assert client.call(home, "enqueue", enqueue, grant=submit.key)["tasks"] == queued
