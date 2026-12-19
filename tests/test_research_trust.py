"""Guard the public host-key file without opening any registered credential."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from test_research_access import target

from labmoor import inventory, state
from labmoor.private import Problem
from labmoor.research import access

SCOPE = dict(system=False, gpu=False, envs=[])


@pytest.mark.parametrize("route", ["permit", "research"])
@pytest.mark.parametrize("case", ["hardlink", "symlink", "other-host", "key-symlink"])
def test_trust_cannot_alias_identity(tmp_path, case, route):
    home = tmp_path.resolve() / "本机"
    host = target(home)
    path = Path(host.known_hosts)
    key = Path(host.identity_file)
    if case == "other-host":
        other = replace(
            host,
            id="second",
            alias="second",
            identity_file=str(path),
            known_hosts=str(home / "other-trust"),
        )
        inventory.save(home, other, other.profile)
    elif case == "hardlink":
        path.unlink()
        path.hardlink_to(key)
    else:
        if case == "key-symlink":
            key, path = path, key
        path.unlink()
        try:
            path.symlink_to(key)
        except OSError:
            pytest.skip("No symlink permission")

    original = Path.open

    def guard(item, *args, **kwargs):
        assert item not in (path, key)
        return original(item, *args, **kwargs)

    with patch.object(Path, "open", guard), pytest.raises(Problem, match="TRUST_UNAVAILABLE"):
        if route == "permit":
            state.authorize(home, host, SCOPE, None)
        else:
            access.endpoint(home, host)
    assert not state.record_path(home, host, "permit").exists()


def test_descriptor_replacement_rejected_before_first_read(tmp_path):
    home = tmp_path.resolve() / "本机"
    host = target(home)
    replacement = home / "replacement"
    replacement.write_bytes(b"fixture-trust")
    original = Path.open

    class NoRead:
        def __init__(self):
            self.stream = original(replacement, "rb")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def read(self, size):
            pytest.fail("read after identity change")

    def swap(path, *args, **kwargs):
        if path == Path(host.known_hosts):
            return NoRead()
        return original(path, *args, **kwargs)

    with patch.object(Path, "open", swap), pytest.raises(Problem, match="TRUST_UNAVAILABLE"):
        access.endpoint(home, host)


def test_unmodified_reference_preserves_original_binding(tmp_path):
    home = tmp_path.resolve() / "本机"
    host = target(home)
    from hashlib import sha256

    from labmoor.private import digest

    expected = digest([host.profile, SCOPE, sha256(b"fixture-trust").hexdigest()])
    assert state.authorize(home, host, SCOPE, expected)["authorized"]
    assert state.permit(home, host)["binding"] == expected
