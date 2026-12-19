"""A checkpoint index is an offline location aid, never a transfer grant."""

import hashlib
import json
import os
from unittest.mock import patch

import pytest
from test_research_cli import call as cli
from test_research_control import peer as peer
from test_research_reading import begin, finish
from test_workbench_http import action, auth, call, live

from labmoor import state, transport
from labmoor.execution import codec
from labmoor.private import Problem, decode, digest, encode, write
from labmoor.research import locations, records, views
from labmoor.workbench.service import Service


def sealed(peer):
    run = begin(peer)
    finish(peer, run)
    return selection(views.detail(peer.home, run))


def selection(detail):
    (f,) = [f for f in detail["files"] if f["can_locate"]]
    assert f["kind"] == "checkpoint" and not f["can_read"] and not f["can_collect"]
    assert not f["verified"] and not f["sha256"]
    return dict(
        run=detail["run"],
        attempt=detail["attempt"],
        submission=detail["submission"],
        name=f["name"],
        bytes=f["bytes"],
        identity=f["identity"],
    )


def test_quarantined_checkpoint_located_once_from_http_and_shared_with_cli(peer, capsys):
    home = peer.home
    terms = sealed(peer)
    before = list(peer.commands)
    write(state.record_path(home, peer.host, "unverified"), {"version": 1})
    with patch.object(transport, "_run", side_effect=AssertionError), live(home) as app:
        assert call(app, body=dict(action="locate", args=terms))[0] == 401
        assert not (home / "research" / "locations").exists()
        bearer = auth(app)
        detail = action(app, bearer, "detail", run=terms["run"])
        assert selection(detail) == terms and not detail["can_recover"]
        public = action(app, bearer, "locate", **terms)
        assert set(public) == {"recorded", "record", "digest"}
        assert public["record"] == "research/locations/" + terms["run"] + ".json"
        path = home / public["record"]
        raw = path.read_bytes()
        first = path.stat().st_mtime_ns
        data = json.loads(raw)
        assert hashlib.sha256(raw).hexdigest() == public["digest"]
        assert data["attempt"] == terms["attempt"] and data["submission"] == terms["submission"]
        assert data["host"] == peer.host.id and data["snapshot"] == detail["snapshot"]
        assert data["runner"] == peer.profile["root"] + "/" + peer.plan["target"]["folder"]
        assert data["output"] == data["runner"] + "/" + terms["attempt"] + "/output"
        assert data["files"][-1]["sha256"] is None
        for key in ("name", "identity", "bytes"):
            assert data["files"][-1][key] == terms[key]
        assert action(app, bearer, "locate", **terms) == public
        result = cli(capsys, home, "locate", "--run", terms["run"])
        assert all(result[k] == v for k, v in public.items())
        assert path.stat().st_mtime_ns == first and path.read_bytes() == raw
        assert all(
            s not in json.dumps(public)
            for s in (data["runner"], peer.host.user, peer.host.address, peer.host.id)
        )
        assert not (home / "research" / "results").exists()
        assert peer.commands == before


def test_early_location_retained_when_terminal_metadata_arrives(peer):
    home = peer.home
    run = begin(peer)
    assert not any(f["can_locate"] for f in views.detail(home, run)["files"])
    path = home / locations.record(home, run)["record"]
    first = path.read_bytes()
    assert not json.loads(first)["files"]
    finish(peer, run)
    terms = selection(views.detail(home, run))
    final = Service(home).handle("locate", terms)
    assert final == locations.record(home, run)
    assert final["record"].endswith("/" + run + ".sealed.json")
    assert json.loads((home / final["record"]).read_bytes())["files"]
    assert path.read_bytes() == first
    assert len(list(path.parent.iterdir())) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"attempt": codec.identifier()},
        {"submission": digest(0)},
        {"bytes": True},
        {"bytes": 100000},
        {"identity": None},
        {"identity": digest(1)},
        {"name": "stdout"},
        {"name": "../elsewhere"},
        {"name": "metrics.json"},
        {"path": "override"},
        {"run": "../../elsewhere"},
    ],
)
def test_browser_cannot_select_another_file_or_destination(peer, change):
    terms = sealed(peer)
    before = list(peer.commands)
    with pytest.raises(Problem):
        Service(peer.home).handle("locate", dict(terms, **change))
    assert not (peer.home / "research" / "locations").exists()
    assert peer.commands == before


@pytest.mark.parametrize("change", ["host", "root", "state"])
def test_resealed_deployment_still_must_match_original_submission(peer, change):
    terms = sealed(peer)
    with records.transaction(peer.home) as db:
        body = decode(db.execute("select body from research_deployments").fetchone()[0])
        if change == "state":
            db.execute("update research_deployments set state='INSTALLED'")
        else:
            if change == "host":
                body["host"] = "elsewhere"
            else:
                body["target"]["root"] = "/another"
            db.execute(
                "update research_deployments set digest=?,body=?", (digest(body), encode(body))
            )
    with pytest.raises(Problem, match="DEPLOYMENT_CHANGED"):
        locations.record(peer.home, terms["run"])
    assert not (peer.home / "research" / "locations").exists()


@pytest.mark.parametrize("mode", ["other", "linked", "damaged", "replaced"])
def test_no_overwrite_or_silent_acceptance_of_altered_or_linked_location(peer, mode):
    terms = sealed(peer)
    path = peer.home / locations.record(peer.home, terms["run"])["record"]
    if mode == "other":
        path.write_bytes(b"keep me")
    elif mode == "linked":
        os.link(path, path.parent / "other")
    elif mode == "damaged":
        body = decode(path.read_bytes())
        path.write_bytes(encode(dict(body, host="oops", files=[])))
    before = path.read_bytes()
    if mode == "replaced":
        with patch.object(
            locations.policy, "publish", side_effect=lambda p, b: p.write_bytes(b"other")
        ):
            with pytest.raises(Problem, match="LOCATION_CONFLICT"):
                locations.record(peer.home, terms["run"])
        assert path.read_bytes() == b"other"
    else:
        with pytest.raises(Problem, match="UNSAFE_PATH|LOCATION_CONFLICT"):
            locations.record(peer.home, terms["run"])
        assert path.read_bytes() == before
