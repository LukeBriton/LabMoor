"""Pinned absolute directory hops, realpath binding and per-node survey isolation."""

import copy
from dataclasses import replace

import pytest
from test_research_control import peer as peer
from test_research_survey import linux, make_env, profile

from labmoor import inventory
from labmoor.private import Problem, digest
from labmoor.research import access, bindings, control, physical, survey, workspace


@pytest.mark.parametrize(
    "aliases,name,code",
    [
        ({"/data": "/outside"}, "/data/a", "ROOT_ALIAS"),
        ({"/data/a": "/dataX/sub"}, "/data/a", "RESOURCE_OUTSIDE_ROOT"),
        ({"/data/a": "/data/b", "/data/b": "/other/d"}, "/data/a/c", "RESOURCE_OUTSIDE_ROOT"),
        ({"/data/a": "/data/b", "/data/b": "/data/a"}, "/data/a/c", "ALIAS_CHANGED"),
        (
            {
                "/data/a": "/data/b",
                "/data/b": "/data/c",
                "/data/c": "/data/d",
                "/data/d": "/data/e",
            },
            "/data/a",
            "ALIAS_CHANGED",
        ),
        ({"/data/a": "/data"}, "/data/a", "RESOURCE_OUTSIDE_ROOT"),
        ({"/data/b": "/data/c"}, "/data/a", "UNUSED_ALIAS"),
        ({"/data/b": "/data/c", "/data/b/input": "/data/x"}, "/data/b/input", "UNUSED_ALIAS"),
    ],
)
def test_reject_unapproved_or_excessive_aliases_before_ssh(aliases, name, code):
    with pytest.raises(Problem, match=code):
        survey.validate(profile("/data", aliases=aliases, resources={"samples": name}))


def test_catalog_and_explicit_environment_are_separate_scopes():
    target = profile(
        "/data",
        aliases={"/existing/virtual": "/prefix"},
        environments=dict(
            env=dict(prefix="/existing/virtual/ml", python="python3", cooperative=True)
        ),
    )
    assert survey.validate(target) == digest(target)
    with pytest.raises(Problem, match="RESOURCE_OUTSIDE_ROOT"):
        survey.validate(
            dict(
                target,
                catalog={"dataset": "/data/current"},
                aliases=dict(target["aliases"], **{"/data/current": "/existing/virtual"}),
            )
        )


@linux
def test_linux_canonical_path_and_corrupt_chain(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    logical = root / "samples"
    intermediate = root / "intermediate"
    direct = root / "data"
    direct.mkdir()
    (direct / "subset").mkdir()
    intermediate.symlink_to(direct)
    logical.symlink_to(intermediate)
    links = {str(logical): str(intermediate), str(intermediate): str(direct)}
    name = str(logical / "subset")
    target = profile(root, aliases=links, resources=dict(samples=name))
    survey.validate(target)
    base = physical.storage(str(root), {})["path"]
    desc = physical.storage(name, links)["path"]
    canonical = bindings.resource(target, "samples", desc, base)
    assert canonical == physical.storage(str(direct / "subset"), {})["path"]
    modified = copy.deepcopy(desc)
    pos = next(i for i, e in enumerate(modified["chain"]) if "link" in e)
    modified["chain"][pos + 1]["identity"][1] += 1
    with pytest.raises(Problem, match="PATH_CHANGED"):
        bindings.resource(target, "samples", modified, base)
    with pytest.raises(Problem, match="PATH_CHANGED"):
        bindings.resource(target, "samples", dict(desc, aliases={}), base)
    with pytest.raises(Problem, match="RESOURCE_CHANGED"):
        bindings.resource(target, "samples", desc, dict(base, chain=[{}]))


@linux
def test_environment_fingerprint_alone_cannot_enlarge_authority(tmp_path):
    prefix = tmp_path / "versions"
    make_env(prefix)
    target = profile(
        tmp_path, environments=dict(env=dict(prefix=str(prefix), cooperative=True, python="python"))
    )
    result = physical.environment(str(prefix), {}, True)
    bindings.environment(target, "env", result)
    for key, value in (
        ("executable", "/outside/python"),
        ("site", "/site"),
        ("cooperative", 1),
        ("shared", None),
        ("prefix", dict(result["evidence"]["prefix"], aliases={str(prefix): "/etc"})),
        ("python", dict(result["evidence"]["python"], links=[])),
    ):
        changed = dict(result["evidence"])
        changed[key] = value
        with pytest.raises(Problem):
            bindings.environment(target, "env", dict(evidence=changed, fingerprint=digest(changed)))


@pytest.mark.parametrize(
    "report,reason",
    [
        (dict(ok=False, error="EACCES", detail={}), "STORAGE_UNAVAILABLE"),
        (dict(ok=True, result={}), "INVALID_OBSERVATION"),
        (dict(ok=True, result=dict(owner=False, local=True, writable=True)), "UNSAFE_STORAGE"),
        (
            dict(ok=True, result=dict(owner=True, local=True, writable=True, free_bytes=10000)),
            "STORAGE_LOW",
        ),
    ],
)
def test_unusable_storage_only_blocks_one_candidate(peer, report, reason):
    other = replace(peer.host, id="other", alias="other", name="Other", address="other.invalid")
    inventory.save(peer.home, other, other.profile)
    workspace.associate(peer.home, other.id, peer.profile)
    key = access.endpoint(peer.home, other)
    access.keep(peer.home, other, "system", key, dict(cpu=128, memory_mib=65536, gpus=None))
    access.keep(
        peer.home,
        other,
        "survey",
        key,
        dict(scope=digest(peer.profile), report=dict(peer.report, storage=report)),
    )
    proposal = control.prepare(
        peer.home, dict(peer.input, hosts=[other.id, peer.host.id], preferred_host=other.id)
    )
    assert proposal["ready"] and proposal["placement"]["host"] == peer.host.id
    bad = proposal["choice"]["candidates"][1]
    assert bad["host"] == other.id and bad["status"] == "BLOCKED" and reason in bad["blocked"]
