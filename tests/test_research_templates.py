"""Local recipes and parameter variants cannot move an approval or silently launch."""

import json

import pytest
from test_research_cli import call
from test_research_control import peer as peer
from test_research_provenance import completed, current_file

from labmoor.private import Problem, digest
from labmoor.research import control, records, templates, variants, views
from labmoor.workbench.service import Service


def test_frozen_recipe_survives_working_file_edits_and_restarts(peer):
    home = peer.home
    original = completed(peer)
    ref = original["source"]
    app = Service(home)
    params = dict(label="双螺旋 稳定版", plan=ref["plan"], confirm=ref["confirm"], mode="frozen")
    before = list(peer.commands)
    saved = app.handle("save-template", params)
    assert saved["source"] == ref and saved["available"] and not saved["archived"]
    args = dict(id=saved["id"], stamp=saved["stamp"])
    current_file(peer).write_text("print('changed')\n")
    app = Service(home)
    draft = app.handle("template", args)
    assert draft["settings"] == original["settings"]
    plan = app.handle("plan", dict(settings=draft["settings"], baseline=draft["source"]))
    assert plan["snapshot"] == original["snapshot"] and plan["run"] != original["run"]
    assert plan["baseline"]["source"] == ref and plan["ready"]
    assert app.handle("index", {})["templates"] == [saved]
    with pytest.raises(Problem, match="TEMPLATE_EXISTS"):
        app.handle("save-template", params)
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        app.handle("template", dict(args, stamp=digest("unrelated")))
    archived = app.handle("template-state", dict(args, archived=True))
    assert archived["archived"] and archived["stamp"] != saved["stamp"]
    with pytest.raises(Problem, match="TEMPLATE_ARCHIVED"):
        app.handle("template", dict(args, stamp=archived["stamp"]))
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        app.handle("template-state", dict(args, archived=False))
    restored = app.handle("template-state", dict(args, stamp=archived["stamp"], archived=False))
    assert not restored["archived"] and restored["stamp"] != saved["stamp"]
    assert peer.commands == before
    encoded = json.dumps([draft, plan, saved, archived, restored])
    assert all(
        item not in encoded for item in (peer.host.address, str(home), peer.host.user, "/fixture")
    )


def test_only_local_nonsensitive_labels_and_immutable_plan_references(peer):
    plan, stamp, _ = peer.prepare()
    for name in ("", "bad/name", "fixture", "other@server", "api_key", " a", "a ", "x" * 49, "２"):
        with pytest.raises(Problem, match="INVALID_TEMPLATE_LABEL"):
            templates.save(peer.home, name, plan["id"], stamp, "current")
    saved = templates.save(peer.home, "Demo", plan["id"], stamp, "current")
    with pytest.raises(Problem, match="TEMPLATE_EXISTS"):
        templates.save(peer.home, "demo", plan["id"], stamp, "current")
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        templates.save(peer.home, "new", plan["id"], digest("stale"), "current")
    with pytest.raises(Problem):
        templates.save(peer.home, "new", plan["id"], stamp, "frozen")
    with pytest.raises(Problem):
        Service(peer.home).handle(
            "template", dict(id=saved["id"], stamp=saved["stamp"], path="untrusted")
        )
    with records.transaction(peer.home) as db:
        db.execute("UPDATE research_templates SET digest=?", (digest("edited"),))
    with pytest.raises(Problem, match="TEMPLATE_CHANGED"):
        templates.settings(peer.home, saved["id"])
    assert peer.commands.count("submit") == 0


def test_recipe_and_literal_variants_cli(peer, tmp_path, capsys):
    old = completed(peer)
    home = peer.home
    item = call(capsys, home, "save-template", "--label", "trial", "--run", old["run"])["template"]
    file = tmp_path / "overrides.toml"
    file.write_text("argv=['--seed','13']\nseconds=30\n")
    plan = call(capsys, home, "plan", "--template", item["id"], "--file", file)["plan"]
    assert plan["settings"]["argv"] == ["--seed", "13"]
    args = ("variants", "--plan", plan["id"], "--confirm", plan["confirm"], "--position", "2")
    batch = call(capsys, home, *args, "--value", "20", "--value", "two words")["plans"]
    assert [row["settings"]["argv"] for row in batch] == [["--seed", "20"], ["--seed", "two words"]]
    assert {row["snapshot"] for row in batch} == {old["snapshot"]}
    assert len({row["attempt"] for row in batch}) == len({row["confirm"] for row in batch}) == 2
    assert len({row["variant"]["group"] for row in batch}) == 1
    assert [row["variant"]["index"] for row in batch] == [1, 2]
    assert all(r["variant"]["parent"] == plan["confirm"] for r in batch)
    call(capsys, home, "archive-template", "--template", item["id"], "--confirm", item["stamp"])
    code = call(capsys, home, "plan", "--template", item["id"], status=3)["error"]["code"]
    assert code == "TEMPLATE_ARCHIVED"
    assert peer.commands.count("submit") == 1


def test_batch_atomicity_invalid_values_and_source_changes(peer):
    home = peer.home
    original, stamp, _ = peer.prepare()
    before = len(views.index(home)["plans"])
    for index, values in (
        (True, ["1", "2"]),
        (3, ["1", "2"]),
        (1, ["1", "1"]),
        (1, ["only"]),
        (1, ["1", "/outside"]),
        (1, ["a", "b\nc"]),
        (1, ["a", "    "]),
        (2, list("1234567")),
        (1, ["safe", "a-sk-b"]),
    ):
        with pytest.raises(Problem):
            variants.prepare(home, original["id"], stamp, index, values)
    assert len(views.index(home)["plans"]) == before
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        variants.prepare(home, original["id"], digest("stale"), 1, ["a", "b"])
    current_file(peer).write_text("print('different')\n")
    with pytest.raises(Problem, match="REVIEW_REQUIRED"):
        variants.prepare(home, original["id"], stamp, 1, ["a", "b"])
    assert len(views.index(home)["plans"]) == before and "submit" not in peer.commands


def test_variant_requires_its_own_approval_and_survives_preflight(peer):
    home = peer.home
    original, stamp, grant = peer.prepare()
    app = Service(home)
    batch = app.handle(
        "variants", dict(plan=original["id"], confirm=stamp, position=2, values=["red", "blue"])
    )["plans"]
    first, second = batch
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.apply(home, first["id"], second["confirm"], grant)
    with pytest.raises(Problem, match="APPROVAL_MISMATCH"):
        control.apply(home, first["id"], first["confirm"], grant)
    assert "submit" not in peer.commands
    review = app.handle(
        "review", dict(operation="launch", params=dict(plan=first["id"], confirm=first["confirm"]))
    )
    assert review["plan"]["settings"]["argv"][1] == "red"
    app.handle("approve", dict(id=review["id"], digest=review["digest"]))
    assert views.detail(home, first["run"])["variant"] == first["variant"]
    assert peer.commands.count("submit") == 1 and second["id"] in {
        p["id"] for p in views.index(home)["plans"]
    }
