"""Offline candidate for one explicitly approved absolute alias. No wire or CLI entry."""

import os
import re
import stat
from contextlib import ExitStack

import conda_read
import path_diagnosis as diag


def components(scope, approved):
    diag.require(diag.digest(scope) == approved)
    diag.require(set(scope) == {"logical", "physical_base", "home", "transitions"})
    logical = scope["logical"]
    diag.require(re.fullmatch(r"miniconda3/envs/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", logical))
    base = scope["physical_base"]
    diag.require(base.startswith("/") and len(base) <= 512)
    parts = base[1:].split("/")
    diag.require(1 <= len(parts) <= 12)
    diag.require(all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", p) for p in parts))
    allowed = scope["transitions"]
    diag.require(isinstance(allowed, list) and len(allowed) <= len(parts))
    diag.require(all(type(i) is int and 1 <= i <= len(parts) for i in allowed))
    diag.require(allowed == sorted(set(allowed)))
    return parts + logical.split("/")[1:]


def link_stamp(home_fd, scope):
    # The approved literal is the sole source of path components.
    name = scope["logical"].split("/")[0]
    before = diag.lookup(home_fd, name)
    diag.require(stat.S_ISLNK(before.st_mode) and before.st_uid == os.getuid())
    diag.require(os.readlink(name, dir_fd=home_fd) == scope["physical_base"])
    after = diag.stamp(diag.lookup(home_fd, name))
    diag.require(diag.stamp(before) == after)
    return after


def observe(home_fd, scope, approved, *, expected_chain=None):
    """A first sample binds directories only. A second needs the approved chain digest."""
    parts = components(scope, approved)
    uid = os.getuid()
    home = os.fstat(home_fd)
    diag.require(uid and uid == os.geteuid() and stat.S_ISDIR(home.st_mode))
    diag.require(home.st_uid == uid and not home.st_mode & 0o022)
    diag.require(scope["home"] == diag.digest(diag.identity(home)))
    original = link_stamp(home_fd, scope)
    chain = []
    watched = []
    with ExitStack() as stack:
        parent = diag.pin(stack, None, "/", True)
        boundary = (os.fstat(parent).st_dev, diag.mount_id(parent))
        for i, name in enumerate(parts, 1):
            named = diag.lookup(parent, name)
            diag.require(stat.S_ISDIR(named.st_mode))
            fd = diag.pin(stack, parent, name, True)
            info = os.fstat(fd)
            diag.require(diag.stamp(info) == diag.stamp(named))
            mount = diag.mount_id(fd)
            following = (info.st_dev, mount)
            diag.require((following != boundary) == (i in scope["transitions"]))
            diag.require(os.access(".", os.X_OK, dir_fd=fd, effective_ids=True))
            if i >= len(parts) - 2:
                diag.require(info.st_uid == uid and not info.st_mode & 0o002)
            chain.append([diag.identity(info), mount])
            watched.append((parent, name, fd, diag.stamp(info), mount))
            parent, boundary = fd, following
        fingerprint = diag.digest(["physical-prefix-v1", approved, original, chain])
        facts = None
        if expected_chain is not None:
            diag.require(fingerprint == expected_chain)
            facts = conda_read.Observation(parent).inspect(parent)
        for step in reversed(watched):
            diag.stable(*step)
        diag.require(link_stamp(home_fd, scope) == original)
        diag.require(diag.identity(os.fstat(home_fd)) == diag.identity(home))
        diag.require(diag.digest(scope) == approved)
        return dict(chain=fingerprint, facts=facts)
