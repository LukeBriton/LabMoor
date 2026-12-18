"""Offline environment decisions and drift, independent of experiment submission."""

import errno
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_hex

from .. import operation
from ..private import Problem, Record, digest, local_file, require
from ..snapshot.policy import folder, tree
from . import builder, checks, observe, records, spec, wheels


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def private_store(home: Path) -> Path:
    return spec.absolute(str(local_file(home).absolute())) / "environments"


def prefix(store: Path, ident: str | None) -> Path | None:
    return None if ident is None else store / "prefixes" / spec.match(ident, r"[a-f0-9]{32}")


def resolution(d: Record, obs: Record) -> str:
    return digest(
        [
            "resolution-v1",
            d["target"],
            d["packages"],
            d["wheels"],
            obs.get("builder"),
            d["environment"],
        ]
    )


def sample(home: Path, d: Record, ident: str | None) -> Record:
    store = private_store(home)
    spec.independent(home, d)
    env = d["environment"]
    managed = env["kind"] == "managed"
    dest = prefix(store, ident)
    resources, issues = observe.resources(d)
    facts: Record = {}
    observed_at = now()
    errors: list[Record] = []
    try:
        if managed and dest is None:
            _, errors = wheels.resolve(d)
            facts = dict(
                source="wheelhouse",
                builder=builder.inputs(d),
                compressed_bytes=sum(w["bytes"] for w in d["wheels"]),
                reserve_bytes=builder.RESERVE,
            )
            errors.extend(builder.platform_issues(d))
            builder.space(store)
        else:
            facts = observe.cache(home, d) if env["kind"] == "cached" else observe.current(d, dest)
            if managed:
                assert dest is not None
                facts.update(builder=builder.inputs(d), installed=builder.inventory(dest))
                errors.extend(builder.platform_issues(d))
            observed_at = facts.get("sampled_at", observed_at)
    except (OSError, Problem) as exc:
        errors.append(dict(code="ENV_" + observe.cause(exc)))
    diagnostics = []
    if "cuda" in facts:
        diagnostics = observe.diagnostics(d, facts)
        if env["kind"] == "cached":
            diagnostics.append(dict(code="CACHE_ONLY"))
    ref = dict(host=d["host"], id=env["id"], kind=env["kind"], root=digest([env, ident]))
    fingerprint = digest(["observed-v1", ref, facts])
    binding = digest(
        [
            "readiness-v1",
            spec.declaration_id(d),
            resolution(d, facts),
            fingerprint,
            resources,
            digest(d),
        ]
    )
    return dict(
        environment=ref,
        observed_at=observed_at,
        project=d["project"],
        source_sha256=d["source_sha256"],
        argv_sha256=d["argv_sha256"],
        entry=d["entry"],
        test_version=d["test_version"],
        target=d["target"],
        required_resources=d["resources"],
        required_cuda=d["cuda"],
        imports=d["imports"],
        accelerator=d["accelerator"],
        packages=d["packages"],
        declaration=spec.declaration_id(d),
        resolution=resolution(d, facts),
        fingerprint=fingerprint,
        binding=binding,
        evidence=facts,
        resources=resources,
        errors=errors,
        issues=diagnostics + issues,
        gpu_verified=False,
        execution_authorized=False,
    )


def changes(before: Record, after: Record) -> list[str]:
    changed = [
        k
        for k in (
            "environment",
            "target",
            "declaration",
            "resolution",
            "resources",
            "fingerprint",
            "binding",
        )
        if before.get(k) != after.get(k)
    ]
    a, b = before["evidence"], after["evidence"]
    changed.extend("evidence." + k for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k))
    return changed


def previous(store: Path, d: Record, key: str) -> Record:
    row = records.load(store, "results", key)
    require(row["outcome"] == "success" and row["config"] == digest(d), "DECLARATION_CHANGED", 3)
    return row


def comparison(home: Path, d: Record, key: str, ident: str | None) -> Record:
    other = previous(private_store(home), d, key)
    require(
        ident is not None
        and other["prefix"]
        and ident != other["prefix"]
        and other["level"] in ("E2", "E3")
        and other["validation"]
        and other["validation"]["runtime"] == d["target"]
        and other["validation"]["imports"] == d["imports"],
        "REBUILD_UNVERIFIED",
        3,
    )
    current = sample(home, d, other["prefix"])
    require(
        not current["errors"] and not current["issues"] and not changes(other["sample"], current),
        "REFERENCE_DRIFT",
        3,
    )
    return other


def scope(d: Record) -> Record:
    return dict(
        ready_scope="cpu_interpreter_and_imports" if d["imports"] else "cpu_interpreter",
        project_compatibility="unverified",
        execution_authorized=False,
    )


def preview(home: Path, path: Path, action: str, record: str | None, compare: str | None) -> Record:
    d = spec.load(path)
    store = private_store(home)
    managed = d["environment"]["kind"] == "managed"
    ident = None
    prior = None
    require(action in ("associate", "build", "validate", "reuse"), "INVALID_ACTION")
    if action in ("associate", "build"):
        require((action == "build") == managed and not record and not compare, "INVALID_ACTION")
    else:
        require(record is not None and d["environment"]["kind"] != "cached", "RECORD_REQUIRED")
        prior = previous(store, d, str(record))
        ident = prior["prefix"]
        require(managed == (ident is not None), "INVALID_RECORD")
        if action == "reuse":
            require(
                managed and prior["level"] in ("E2", "E3") and prior["validation"],
                "PREFIX_NOT_READY",
                3,
            )
        else:
            require(prior["action"] == ("build" if managed else "associate"), "INVALID_ACTION")
        if compare:
            require(action == "validate" and managed, "INVALID_ACTION")
            comparison(home, d, compare, ident)
    row = sample(home, d, ident)
    blockers = list(row["errors"])
    if prior:
        blockers.extend(row["issues"])
        drift = changes(prior["sample"], row)
        if drift:
            blockers.append(dict(code="DRIFT", fields=drift))
    return dict(
        action=action,
        config=digest(d),
        record=record,
        compare=compare,
        prefix=ident,
        sample=row,
        blockers=blockers,
    )


def plan(
    home: Path, path: Path, action: str, record: str | None = None, compare: str | None = None
) -> Record:
    proposal = preview(home, path, action, record, compare)
    if proposal["blockers"]:
        return dict(plan=proposal, error=dict(code="NOT_ELIGIBLE", reasons=proposal["blockers"]))
    store = private_store(home)
    tree(store.parent)
    folder(store.parent, store.name)
    issued = now()
    proposal.update(
        nonce=token_hex(16),
        issued_at=issued,
        expires_at=(datetime.fromisoformat(issued) + timedelta(minutes=5)).isoformat(),
        controller=observe.local_identity(),
        file=digest(str(path.absolute())),
        store=digest(str(store)),
    )
    return dict(plan=proposal, plan_digest=records.save(store, "plans", proposal))


def check(home: Path, path: Path, plan: Record) -> Record:
    stamp = now()
    require(plan["issued_at"] <= stamp < plan["expires_at"], "APPROVAL_EXPIRED", 3)
    require(
        plan["controller"] == observe.local_identity()
        and plan["file"] == digest(str(path.absolute()))
        and plan["store"] == digest(str(private_store(home))),
        "BINDING_CHANGED",
        3,
    )
    current = preview(home, path, plan["action"], plan["record"], plan["compare"])
    require(
        not current["blockers"]
        and current["config"] == plan["config"]
        and not changes(plan["sample"], current["sample"]),
        "PREVIEW_CHANGED",
        3,
    )
    d = spec.load(path)
    require(digest(d) == plan["config"], "PREVIEW_CHANGED", 3)
    return d


def perform(home: Path, path: Path, plan: Record, d: Record) -> Record:
    action = plan["action"]
    ident = plan["prefix"]
    validation = None
    level = "E0"
    store = private_store(home)
    if action == "build":
        ident = plan["nonce"]
        dest = prefix(store, ident)
        assert dest is not None
        folder(store, "prefixes")
        builder.install(dest, d, plan["sample"]["evidence"]["builder"])
    elif action in ("validate", "reuse"):
        validation = checks.validate(d, prefix(store, ident))
        level = "E1" if ident is None else "E3" if plan["compare"] else "E2"
    row = sample(home, d, ident)
    require(digest(spec.load(path)) == plan["config"] and not row["errors"], "POSTCHECK_FAILED", 5)
    if action == "build":
        assert dest is not None
        builder.verify_installation(dest, d)
        require(
            not [x for x in row["issues"] if "package" in x or "module" in x]
            and row["resolution"] == plan["sample"]["resolution"]
            and row["evidence"]["packages"]
            == {spec.package_key(k): v for k, v in d["packages"].items()},
            "INSTALL_MISMATCH",
            5,
        )
    else:
        require(not changes(plan["sample"], row), "DRIFT", 5)
    if validation:
        require(not row["issues"], "POSTCHECK_FAILED", 5)
        if plan["compare"]:
            other = comparison(home, d, plan["compare"], ident)
            # The full inventory includes prefix-specific configuration and scripts.
            old = other["sample"]
            require(
                old["resolution"] == row["resolution"]
                and validation == other["validation"]
                and all(
                    old["evidence"][k] == row["evidence"][k]
                    for k in ("packages", "imports", "executable_sha256")
                ),
                "REBUILD_MISMATCH",
                5,
            )
    return dict(
        sample=row,
        prefix=ident,
        level=level,
        validation=validation,
        validated_at=now() if validation else None,
        ready=validation is not None,
    )


def apply(home: Path, path: Path, action: str, key: str) -> Record:
    store = private_store(home)
    plan = records.load(store, "plans", key)
    require(plan["action"] == action, "WRONG_APPROVAL", 3)
    require(not (store / "consumed" / key).exists(), "APPROVAL_CLOSED", 3)
    approved = check(home, path, plan)
    private = dict(
        environment=approved["environment"],
        mappings=approved["mappings"],
        manifest=str(path.absolute()),
        store=str(store),
    )
    operation.confirm(
        json.dumps(dict(plan=plan, paths=private), sort_keys=True)
        + "\nLocal only. Check private paths and "
        "hashes. Validation/reuse executes trusted CPU imports without a sandbox.",
        "ENV " + action.upper() + " " + key,
    )
    d = check(home, path, plan)
    records.consume(store, key)
    result = dict(
        action=action,
        **scope(d),
        plan_digest=key,
        config=plan["config"],
        compare=plan["compare"],
        parent=plan["record"],
        started_at=now(),
    )
    try:
        result.update(perform(home, path, plan, d), outcome="success")
    except (Problem, OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
        code = (
            exc.code
            if isinstance(exc, Problem)
            else (
                "INTERRUPTED"
                if isinstance(exc, KeyboardInterrupt)
                else "DISK_FULL"
                if isinstance(exc, OSError) and exc.errno == errno.ENOSPC
                else "LOCAL_IO"
            )
        )
        result.update(
            outcome="failed",
            error=dict(code=code),
            ready=False,
            level=None,
            prefix=plan["nonce"] if action == "build" else plan["prefix"],
        )
    result.update(finished_at=now())
    return dict(record=records.save(store, "results", result), **result)


def assess(home: Path, path: Path, key: str | None, expected: str | None = None) -> Record:
    store = private_store(home)
    d = spec.load(path)
    if expected is not None:
        spec.match(expected, spec.SHA)
    if key is None:
        row = sample(home, d, None)
        return dict(
            **scope(d),
            ready=False,
            record=None,
            level=None,
            historical_level=None,
            observed=row,
            validated_at=None,
            drift=[],
            reasons=row["errors"] + row["issues"] + [dict(code="VALIDATION_REQUIRED")],
        )
    saved = records.load(store, "results", key)
    require(saved["outcome"] == "success", "FAILED_RECORD", 3)
    require(saved["config"] == digest(d), "DECLARATION_CHANGED", 3)
    row = sample(home, d, saved["prefix"])
    fields = changes(saved["sample"], row)
    reasons = row["errors"] + row["issues"]
    if fields:
        reasons.append(dict(code="DRIFT", fields=fields))
    if expected is not None and expected != row["binding"]:
        reasons.append(dict(code="BINDING_CONFLICT"))
    if not saved["ready"]:
        reasons.append(dict(code="VALIDATION_REQUIRED"))
    return dict(
        **scope(d),
        ready=not reasons,
        record=key,
        level=saved["level"] if not reasons else None,
        historical_level=saved["level"],
        validation=saved["validation"],
        validated_at=saved["validated_at"],
        observed=row,
        drift=fields,
        reasons=reasons,
    )
