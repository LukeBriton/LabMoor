"""Real object-1 bytes, deployment, receipt, process and local storage. No research SSH."""

import hashlib
import os
import shlex
import time
from dataclasses import asdict, replace
from unittest.mock import patch

from test_research_access import target
from test_research_control import authorize, register
from test_research_object_wire import SOURCE
from test_research_worker import linux, local_boot

from labmoor import transport
from labmoor.private import decode, write
from labmoor.research import access, control, deployment, records, survey, sync_tasks, workspace
from labmoor.research import protocol as wire
from labmoor.workbench.service import Service


@linux
def test_large_download_after_explicit_restart(tmp_path):
    import pwd

    home = tmp_path.resolve() / "controller"
    root = tmp_path.resolve() / "lab"
    root.mkdir(mode=0o700)
    host = replace(target(home), user=pwd.getpwuid(os.getuid()).pw_name)
    write(home / "inventory.json", dict(version=1, hosts=[asdict(host)]))
    config = dict(root=str(root), resources={}, aliases={}, catalog={}, environments={})
    scope = survey.validate(config)
    auth = authorize(home, host, ["survey", "observe"], scope)
    invoke = transport._run
    requests = []

    def pipe(argv, payload, timeout, **opts):
        assert argv[-2] == host.address
        if "object_limit" in opts:
            requests.append(decode(payload))
        return invoke(shlex.split(argv[-1])[1:], payload, timeout, **opts)

    with patch.object(transport, "_run", side_effect=pipe):
        report = survey.inspect(home, host, auth, config)
        access.observe(home, host, auth, scope)
        fs = report["storage"]["result"]["path"]["chain"][-1]["mount"]["fs"]
        # Local-only test adaptation for WSL1 and CI mounts.
        if not report["storage"]["result"]["local"]:
            report["storage"]["result"]["local"] = True
            access.keep(
                home, host, "survey", access.endpoint(home, host), dict(scope=scope, report=report)
            )
        with patch.object(deployment, "command", return_value=local_boot(fs)):
            install = deployment.preview(home, host, cooperative=True)
            key = authorize(home, host, ["install", "hello"], wire.h("install", install))
            info = deployment.deploy(home, host, install, key)
            workspace.associate(home, host.id, config, install=info["target"]["folder"])
            project = tmp_path.resolve() / "project"
            settings = register(home, project, host)
            (project / "run.py").write_bytes(SOURCE)
            plan = control.prepare(home, settings)
            assert plan["ready"]
            confirm = records.plan_digest(plan)
            grant = authorize(home, host, ["hello", "preflight", "submit"], confirm)
            view = control.apply(home, plan["id"], confirm, grant)
            run = view["run"]
            _, entry = control.existing(home, run)
            recovery = authorize(
                home, host, ["hello", "status"], control.recovery_scope(entry), view["attempt"]
            )
            for _ in range(20):
                result = control.recover(home, run, "status", recovery)
                if not result["held"]:
                    break
                time.sleep(0.1)
            assert result["execution"] == "SUCCEEDED"
            obj = sync_tasks.listing(home, "checkpoint", 0, run)["items"][0]
            assert obj["sha256"] is None and obj["can_download"]
            params = dict(run=run, key=obj["key"])
            for n in range(2):
                app = Service(home)
                review = app.handle("review", dict(operation="download", params=params))
                assert review["download"]["offset"] == n * 32 * 1024**2
                step = app.handle("approve", dict(id=review["id"], digest=review["digest"]))[
                    "window"
                ]
                assert len(requests) == n
                result = app.handle("pull", dict(ticket=step["ticket"]))
                assert result["outcome"] == ("CONTINUE" if not n else "VERIFIED")
                app.reader.close()
            assert [r["length"] for r in requests] == [32 * 1024**2, 2 * 1024**2 + 9]
            checked = Service(home).handle("download-check", params)
            assert checked["verified"]
            path = home / checked["location"]
            original = root / info["target"]["folder"] / view["attempt"] / "output" / "epoch.pt"
            with original.open("rb") as src, path.open("rb") as dst:
                assert hashlib.file_digest(src, "sha256").hexdigest() == checked["sha256"]
                assert hashlib.file_digest(dst, "sha256").hexdigest() == checked["sha256"]
            assert not path.stat().st_mode & 0o077
