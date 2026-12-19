"""Private root observations are projected as bounded facts, never deployment authority."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_research_control import Local
from test_research_control import peer as peer

from labmoor import state, transport
from labmoor.private import Problem, digest, encode
from labmoor.research import access, storage, views


def component(index, mode, uid=0):
    return dict(
        identity=[1, index, uid, 1, 0o040000 | mode],
        writable=bool(mode & 0o022),
        sticky=bool(mode & 0o1000),
        acl=dict(access=None, default=None),
        mount=dict(id=87212, fs="ext4", source=digest("device"), noexec=False, readonly=False),
    )


def observed_root():
    return dict(
        path=dict(
            physical="/fixture",
            aliases={},
            chain=[component(1, 0o777), component(2, 0o770, 101)],
        ),
        writable=True,
        owner=True,
        local=True,
        free_bytes=8 * 1024**3,
    )


def summary(data):
    return storage.summary(
        dict(root="/fixture", aliases={}),
        dict(storage=dict(ok=True, result=data), node=dict(uid=101)),
    )


def test_visible_shared_root_still_needs_approval(tmp_path):
    with pytest.raises(Problem, match="SHARED_WRITABLE"):
        Local(tmp_path, root_observation=observed_root())


def test_root_observation_is_strictly_aggregate():
    projected = summary(observed_root())
    assert projected == dict(
        error=None,
        filesystem="ext4",
        free_bytes=8 * 1024**3,
        readonly=False,
        noexec=False,
        owner=True,
        writable=True,
        group_write=True,
        other_write=False,
        sticky=False,
        shared_ancestors=1,
        unrestricted=1,
        acl_levels=0,
        other_owners=0,
    )
    for key in ("fixture", "87212", "101", digest("device"), "physical", "identity"):
        assert key.encode() not in encode(projected)


def test_acl_sticky_and_untrusted_owner_are_independent():
    data = observed_root()
    parent = component(1, 0o1777, 500)
    parent["acl"].update(access=digest("acl"), default=digest("acl-default"))
    data["path"]["chain"] = [parent, component(2, 0o777, 501)]
    data["owner"] = False
    projected = summary(data)
    assert projected["unrestricted"] == 1
    assert projected["shared_ancestors"] == 1
    assert projected["other_write"] and not projected["owner"]
    assert projected["acl_levels"] == 1 and projected["other_owners"] == 2
    assert digest("acl").encode() not in encode(projected)


def test_unknown_filesystem_never_reflected():
    data = observed_root()
    data["local"] = False
    data["path"]["chain"][-1]["mount"].update(fs="secret-mount", readonly=True, noexec=True)
    data.update(writable=False, free_bytes=0)
    seen = summary(data)
    assert seen["filesystem"] is None and b"secret-mount" not in encode(seen)
    assert seen["readonly"] and seen["noexec"] and seen["free_bytes"] == 0


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.update(owner=False),
        lambda r: r.update(free_bytes=True),
        lambda r: r.update(free_bytes=-1),
        lambda r: r.update(local=False),
        lambda r: r["path"].update(physical="/different"),
        lambda r: r["path"].update(chain=[]),
        lambda r: r["path"]["chain"][-1].update(sticky=True),
        lambda r: r["path"]["chain"][-1].update(acl={}),
        lambda r: r["path"]["chain"][0]["mount"].update(source=None),
    ],
)
def test_partial_or_contradictory_evidence_is_unknown(change):
    data = observed_root()
    change(data)
    assert summary(data) == {"error": "INVALID_OBSERVATION"}


@pytest.mark.parametrize(
    "error,shown", [("EACCES", "EACCES"), ("PRIVATE_NAME", "STORAGE_UNAVAILABLE")]
)
def test_failed_observation_uses_bounded_error_codes(peer, error, shown):
    peer.report["storage"] = dict(ok=False, error=error, detail=dict(user="sensitive"))
    peer.update()
    row = views.index(peer.home)["nodes"][0]
    assert row["storage"] == dict(error=shown)
    assert b"sensitive" not in encode(row) and row["runner"]["state"] == "DRIFT"


def test_only_scope_matched_survey_can_expose_facts(peer):
    with patch.object(transport, "_run") as remote:
        peer.report["storage"]["result"] = observed_root()
        body = dict(scope=digest(peer.profile), report=peer.report)
        old = (state.now() - timedelta(hours=2)).isoformat()
        access.keep(peer.home, peer.host, "survey", peer.binding, body, at=old)
        row = views.index(peer.home)["nodes"][0]
        assert row["survey_at"] == old
        assert row["storage"]["group_write"] and not row["survey_fresh"]
        assert row["storage"]["free_bytes"] == 8 * 1024**3
        access.keep(peer.home, peer.host, "survey", peer.binding, dict(body, scope=digest("other")))
        assert views.index(peer.home)["nodes"][0]["storage"] is None
        access.keep(peer.home, peer.host, "survey", digest("other"), body)
        assert views.index(peer.home)["nodes"][0]["storage"] is None
        remote.assert_not_called()
