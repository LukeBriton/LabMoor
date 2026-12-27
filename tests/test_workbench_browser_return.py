"""Private workbench return is optional, bounded to one process, and separate from actions."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from test_research_control import peer as peer
from test_workbench_http import auth, call, code, live
from test_workbench_reopen import rotate

from labmoor.workbench import pairing

PATH = "/v1/session"


@pytest.fixture
def clock(monkeypatch):
    tick = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(pairing, "time", SimpleNamespace(monotonic=lambda: tick.now))
    return tick


def operation(app, op, bearer=None, **fields):
    status, result = call(app, PATH, dict(op=op, **fields), bearer)
    assert status == 200, result.get("error")
    return result["result"]


def response(app, enrollment):
    import hmac

    binding = enrollment["binding"]
    nonce = operation(app, "challenge", binding=binding)["nonce"]
    signed = f"labmoor-browser-return-1\n{binding}\n{nonce}".encode("ascii")
    proof = hmac.digest(bytes.fromhex(enrollment["key"]), signed, "sha256").hex()
    return dict(op="resume", binding=binding, nonce=nonce, proof=proof)


def active(app, token):
    return call(app, body=dict(action="index", args={}), bearer=token)[0] == 200


def test_only_explicit_remember_survives_the_first_eight_hours(peer, clock, capsys):
    with live(peer.home) as app:
        first = auth(app)
        assert operation(app, "info", first) == dict(remembered=False, binding=None, seconds=28800)
        clock.now += pairing.SESSION_SECONDS
        assert not active(app, first)
        assert call(app, PATH, dict(op="remember"), first)[0] == 401
        rotate(app)
        current = auth(app)
        enrollment = operation(app, "remember", current)
        assert set(enrollment) == {"binding", "key"}
        assert operation(app, "info", current)["remembered"]
        clock.now += 3 * pairing.SESSION_SECONDS
        app.session.expire()
        assert not active(app, current)
        fresh = operation(app, **response(app, enrollment))
        assert fresh["seconds"] == 28800
        assert active(app, fresh["bearer"]) and not active(app, current)
        rotate(app)
        assert call(app, PATH, dict(op="challenge", binding=enrollment["binding"]))[0] == 400
        assert not active(app, fresh["bearer"])
        new = auth(app)
        assert not operation(app, "info", new)["remembered"]
    assert capsys.readouterr() == ("", "")


def test_overlap_preserves_only_original_deadline_and_forget_preserves_remaining_time(peer, clock):
    with live(peer.home) as app:
        token = auth(app)
        entry = operation(app, "remember", token)
        clock.now += 28800 - 30
        fresh = operation(app, **response(app, entry))["bearer"]
        assert active(app, token) and active(app, fresh)
        assert operation(app, "info", token)["seconds"] == 30
        clock.now += 30
        assert not active(app, token)
        active_page = operation(app, **response(app, entry))
        assert active_page["seconds"] == 28770
        pending = response(app, entry)
        kept = operation(app, "forget", fresh, binding=entry["binding"])
        assert kept["seconds"] == active_page["seconds"]
        assert active(app, kept["bearer"]) and not active(app, active_page["bearer"])
        assert call(app, PATH, pending)[0] == 400
        assert not operation(app, "info", kept["bearer"])["remembered"]
        clock.now += kept["seconds"]
        assert not active(app, kept["bearer"])


def test_forget_in_another_tab_uses_that_tabs_original_deadline(peer, clock):
    with live(peer.home) as app:
        current = auth(app)
        entry = operation(app, "remember", current)
        clock.now += pairing.SESSION_SECONDS - 30
        sibling = operation(app, **response(app, entry))["bearer"]
        kept = operation(app, "forget", current, binding=entry["binding"])
        assert kept["seconds"] == 30 and active(app, kept["bearer"])
        assert not active(app, current) and not active(app, sibling)
        clock.now += 30
        assert not active(app, kept["bearer"])


def test_parallel_browser_returns_share_one_term_and_challenges_are_single_use(peer, clock):
    with live(peer.home) as app:
        token = auth(app)
        entry = operation(app, "remember", token)
        stale = response(app, entry)
        clock.now += pairing.CHALLENGE_SECONDS
        assert call(app, PATH, stale)[0] == 400
        clock.now += pairing.SESSION_SECONDS
        one, two = response(app, entry), response(app, entry)
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda body: call(app, PATH, body), [one, two, one]))
        assert sorted(status for status, _ in results) == [200, 200, 400]
        tokens = {result["result"]["bearer"] for status, result in results if status == 200}
        assert len(tokens) == 1 and token not in tokens
        assert call(app, PATH, two)[0] == 400
        pending = [response(app, entry) for _ in range(pairing.CHALLENGES + 1)]
        assert call(app, PATH, pending[0])[0] == 400
        assert call(app, PATH, pending[-1])[0] == 200


def test_strict_origin_closed_shapes_and_no_browser_management_through_actions(peer):
    with live(peer.home) as app:
        token = auth(app)
        for headers in (
            {"Cookie": "invalid=1"},
            {"Origin": "null"},
            {"Sec-Fetch-Site": "cross-site"},
            {"X-LabMoor": "ipc"},
            {"Content-Type": "text/plain"},
        ):
            assert call(app, PATH, dict(op="remember"), token, headers=headers)[0] == 403
        assert call(app, PATH, dict(op="remember", extra=None), token)[0] == 400
        assert call(app, PATH, dict(op="remember"))[0] == 401
        assert call(app, body=dict(action="remember", args={}), bearer=token)[0] == 400
        assert call(app, PATH, method="GET")[0] == 404
        assert not operation(app, "info", token)["remembered"]
        entry = operation(app, "remember", token)
        assert call(app, PATH, dict(op="remember"), token)[0] == 400
        assert call(app, PATH, dict(op="challenge", binding=entry["binding"]), token)[0] == 400
        assert call(app, PATH, dict(op="forget", binding=""), token)[0] == 400
        for invalid in (None, True, [], {}, 1, "not a proof"):
            trial = response(app, entry)
            assert call(app, PATH, dict(trial, proof=invalid)) == (
                400,
                dict(error="BROWSER_CHANGED"),
            )
            assert call(app, PATH, trial)[0] == 400
        assert active(app, token)


def test_new_process_cannot_honor_a_previous_browser_or_pairing_file(peer):
    with live(peer.home) as app:
        original = code(app)
        enrollment = operation(app, "remember", auth(app))
        held = response(app, enrollment)
    with live(peer.home) as other:
        assert call(other, PATH, held)[0] == 400
        assert call(other, "/v1/pair", dict(code=original))[0] == 401
        assert not operation(other, "info", auth(other))["remembered"]
