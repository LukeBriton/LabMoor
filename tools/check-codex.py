"""Opt-in Codex app-server smoke test. Run with the development Python and a clean wheel.

An isolated local Codex client receives synthetic records only. No model turn is made.
"""

import argparse
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch


def client(
    root,
    exe,
    python,
    controller,
    key=None,
    active=None,
    *,
    study=None,
    controller_grant=None,
    controller_profile=False,
    legacy=False,
):
    if not (
        (bool(study) != bool(controller_grant) and key is None and active is None)
        or (not study and not controller_grant and key and active)
    ):
        raise ValueError("Choose exactly one client profile")
    profile = root / "user"
    app = profile / "AppData" / "Roaming"
    local = profile / "AppData" / "Local"
    home = profile / ".codex"
    project = profile / "project"
    for folder in (app, local, home, project):
        folder.mkdir(mode=0o700, parents=True)
    # Do not pass through the operator's provider configuration or authentication environment.
    env = {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "COMSPEC",
            "PATHEXT",
            "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS",
        )
        if k in os.environ
    }
    search = [str(python.parent), str(exe.parent)]
    if os.name == "nt":
        search.extend((str(Path(os.environ["SystemRoot"]) / "System32"), os.environ["SystemRoot"]))
    else:
        search.extend(("/bin", "/usr/bin"))
    env.update(
        CODEX_HOME=str(home),
        HOME=str(profile),
        USERPROFILE=str(profile),
        APPDATA=str(app),
        LOCALAPPDATA=str(local),
        TEMP=str(root),
        TMP=str(root),
        TMPDIR=str(root),
        PATH=os.pathsep.join(search),
        NO_COLOR="1",
        CODEX_DISABLE_UPDATE_CHECK="1",
        OTEL_SDK_DISABLED="true",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        ALL_PROXY="http://127.0.0.1:1",
    )
    profile_args = ["--legacy"] if legacy else []
    options = ["-I", "-B", "-m", "labmoor", "--home", str(controller), "agent", *profile_args]
    config = """
model = "local-test-only"
model_provider = "synthetic"
check_for_update_on_startup = false
web_search = "disabled"
[analytics]
enabled = false
[features]
apps = false
[model_providers.synthetic]
name = "test"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
"""
    if controller_grant:
        options = [
            "-I",
            "-B",
            "-m",
            "labmoor",
            "controller",
            "--home",
            str(controller),
            "mcp",
            "--grant",
            controller_grant,
            *profile_args,
        ]
        config += f"""
[mcp_servers.labmoor_controller]
command = {json.dumps(str(python))}
args = {json.dumps(options)}
startup_timeout_sec = 25
tool_timeout_sec = 15
"""
    elif study:
        config += f"""
[mcp_servers.labmoor_study]
command = {json.dumps(str(python))}
args = {json.dumps([*options, "--study", study])}
startup_timeout_sec = 25
tool_timeout_sec = 200
"""
        if controller_profile:
            # Only the LabMoor subprocess needs the original ~/ trust paths.
            variable = "USERPROFILE" if os.name == "nt" else "HOME"
            config += (
                f"[mcp_servers.labmoor_study.env]\n{variable} = {json.dumps(str(Path.home()))}\n"
            )
            if os.name == "nt":
                config += f"ProgramData = {json.dumps(os.environ['ProgramData'])}\n"
    else:
        config += f"""
[mcp_servers.labmoor]
command = {json.dumps(str(python))}
args = {json.dumps([*options, "--brief", key])}
enabled_tools = ["labmoor_status","labmoor_result"]
startup_timeout_sec = 25
tool_timeout_sec = 10
[mcp_servers.labmoor_live]
command = {json.dumps(str(python))}
args = {json.dumps([*options, "--live", active])}
startup_timeout_sec = 25
tool_timeout_sec = 15
"""
    (home / "config.toml").write_text(config, encoding="utf-8")
    process = subprocess.Popen(
        [str(exe), "app-server", "--stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=project,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    return process, project


def initialize(process, project, *, timeout=45):
    packets = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                packets.put(json.loads(line))
        finally:
            packets.put(None)

    threading.Thread(target=read, daemon=True).start()

    def rpc(method, params, ident=None):
        assert method in {
            "initialize",
            "initialized",
            "mcpServerStatus/list",
            "mcpServer/tool/call",
            "thread/start",
        }
        msg = dict(method=method, params=params)
        if ident is not None:
            msg["id"] = ident
        process.stdin.write(json.dumps(msg).encode() + b"\n")
        process.stdin.flush()
        if ident is None:
            return
        deadline = time.monotonic() + timeout
        while True:
            packet = packets.get(timeout=max(0, deadline - time.monotonic()))
            if packet is None:
                raise RuntimeError("Codex app-server closed")
            if packet.get("id") == ident:
                if "error" in packet:
                    raise RuntimeError("Local client rejected " + method)
                return packet["result"]

    rpc(
        "initialize",
        dict(
            clientInfo=dict(name="labmoor_test", title="local check", version="1"),
            capabilities=dict(experimentalApi=True),
        ),
        1,
    )
    rpc("initialized", {})
    item = rpc("thread/start", dict(cwd=str(project), ephemeral=True, sandbox="read-only"), 2)
    thread = item["thread"]["id"]
    status = rpc("mcpServerStatus/list", dict(threadId=thread, limit=5), 3)
    return rpc, thread, status


def interop(process, project, revoke, decline, close, forbidden):
    rpc, thread, status = initialize(process, project)
    servers = [r for r in status["data"] if r.get("name") == "labmoor"]
    assert len(servers) == 1 and set(servers[0]["tools"]) == {"labmoor_status", "labmoor_result"}

    scopes = [r for r in status["data"] if r.get("name") == "labmoor_live"]
    assert len(scopes) == 1 and len(scopes[0]["tools"]) == 22
    names = set(scopes[0]["tools"])
    checked = set()

    def tool(name, args, n, server="labmoor"):
        params = dict(threadId=thread, server=server, tool=name, arguments=args)
        result = rpc("mcpServer/tool/call", params, n)
        assert not any(w in json.dumps(result) for w in forbidden)
        return result

    first = tool("labmoor_status", {}, 4)
    assert not first.get("isError")
    assert first["structuredContent"]["items"][0]["execution"] == "SUCCEEDED"
    second = tool("labmoor_result", dict(index=1), 5)
    assert not second.get("isError")
    assert second["structuredContent"]["item"]["scores"] == {"accuracy": 0.75, "loss": 0.33}
    assert not any(
        w in json.dumps(second) for w in ("private-user", "sensitive", "training_log", "/fixture")
    )
    revoke()
    after = tool("labmoor_result", dict(index=1), 6)
    assert after["isError"] and "BRIEF_CLOSED" in str(after)

    def query(verb, **arguments):
        name = "labmoor_" + verb
        checked.add(name)
        result = tool(name, arguments, 100 + len(checked), server="labmoor_live")
        if result.get("isError"):
            raise RuntimeError("Synthetic tool failed: " + name)
        body = result["structuredContent"]
        assert body["untrusted"] and body["source"] == "LOCAL_RECORDS"
        return body

    assert query("scope")["runs"] == 2
    assert query("list_hosts")["items"][0]["host"] == 1
    assert query("get_host", host=1)["item"]["binding_current"]
    query("list_environments", host=1)
    assert query("get_connectivity", host=1)["current"] == "UNKNOWN"
    assert query("list_projects")["items"][0]["python_files"] == 1
    assert query("list_experiments", limit=1)["next_offset"] == 1
    assert query("get_experiment", run=2)["item"]["execution"] == "SUCCEEDED"
    assert query("get_attempt", run=1)["item"]["run"] == 1
    assert query("list_artifacts", run=1)["items"][0]["kind"] == "log"
    assert query("list_sync_tasks")["items"][0]["run"] == 1
    assert query("get_metrics", run=1)["item"]["scores"]["accuracy"] == 0.75
    assert len(query("get_comparison", runs=[1, 2])["items"]) == 2
    assert query("get_logs", run=1, stream="stdout")["verified"]
    assert query("validate", run=1)["snapshot"] == "VERIFIED"
    assert query("preview_placement", run=1)["items"][0]["host"] == 1
    assert query("create_draft", run=1)["remaining"] == 7
    budgets = [dict(seconds=12), dict(seconds=13)]
    assert query("create_variants", run=1, budgets=budgets)["remaining"] == 5
    assert len(query("list_drafts")["items"]) == 3
    assert query("request_status", run=1)["item"]["state"] == "PENDING"
    assert query("request_sync", run=1, object=2)["item"]["state"] == "PENDING"
    decline()
    assert [r["state"] for r in query("list_requests")["items"]] == ["DECLINED", "PENDING"]
    assert names == checked
    for n, run, code in ((501, False, "INVALID_ARGUMENTS"), (502, 3, "NOT_SHARED")):
        invalid = tool("labmoor_get_experiment", dict(run=run), n, server="labmoor_live")
        assert invalid["isError"] and code in str(invalid)
    close()
    closed = tool("labmoor_list_requests", {}, 503, server="labmoor_live")
    assert closed["isError"] and "SHARE_CLOSED" in str(closed)


def study_client(process, project):
    """Return the five-tool RPC adapter. Do not issue an approval or make a model call."""
    rpc, thread, status = initialize(process, project, timeout=210)
    names = {
        "labmoor_" + n
        for n in ("get_study", "run_trial", "supervise_trial", "analyze_study", "plot_study")
    }
    assert len(status["data"]) == 1
    server = status["data"][0]
    assert server["name"] == "labmoor_study" and set(server["tools"]) == names
    ident = 3

    def invoke(verb, **arguments):
        nonlocal ident
        name = "labmoor_" + verb
        assert name in names
        ident += 1
        return rpc(
            "mcpServer/tool/call",
            dict(threadId=thread, server="labmoor_study", tool=name, arguments=arguments),
            ident,
        )

    return invoke


def finish_client(process):
    process.stdin.close()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.terminate()
        process.wait(timeout=5)
        raise
    assert process.returncode == 0


def main():
    if not __debug__:
        raise RuntimeError("Run without optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true", help="Use initialize-only stdio")
    parser.add_argument("--codex", type=Path, required=True, help="trusted local Codex executable")
    parser.add_argument(
        "--python", type=Path, required=True, help="Python with a tested LabMoor wheel"
    )
    args = parser.parse_args()
    assert args.codex.is_file() and args.python.is_file()

    repo = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(repo / "src"), str(repo / "tests")]
    from test_agent_briefs import issue, sample
    from test_agent_live import share
    from test_agent_study import finish, open_study
    from test_research_control import Local

    from labmoor import transport
    from labmoor.agent import grants, receipts, sharing, study, trial
    from labmoor.workbench.service import Service

    with tempfile.TemporaryDirectory(prefix="labmoor-client-") as folder:
        root = Path(folder).resolve()
        peer = Local(root)
        with patch.object(transport, "_run", side_effect=peer.receive):
            peer.setup()
            run = sample(peer)
            key = issue(peer.home, run, True)
            peer.events = []
            peer.live = True
            other = sample(peer)
            active = share(
                peer.home,
                [run, other],
                hosts=[peer.host.id],
                projects=["example"],
                logs=[run],
                metrics=True,
                prepare=True,
                request=True,
            )

        def decline():
            Service(peer.home).handle(
                "agent-decline", dict(share=receipts.handle(active), number=1)
            )

        process, project = client(
            root,
            args.codex.absolute(),
            args.python.absolute(),
            peer.home,
            key,
            active,
            legacy=args.legacy,
        )
        try:
            interop(
                process,
                project,
                lambda: sharing.revoke(peer.home, key),
                decline,
                lambda: grants.revoke(peer.home, active),
                (
                    run,
                    other,
                    active,
                    key,
                    "/fixture",
                    "private-user",
                    "training_log",
                    "metrics.json",
                ),
            )
        finally:
            finish_client(process)
        peer.live = True
        peer.events = []
        with patch.object(transport, "_run", side_effect=peer.receive):
            study_key = open_study(peer)
            data = study.load(peer.home, study_key)
            trial.launch(peer.home, study_key, data, 1)
            finish(peer)
            trial.supervise(peer.home, study_key, data, 1)
        process, project = client(
            root / "study",
            args.codex.absolute(),
            args.python.absolute(),
            peer.home,
            study=study_key,
            legacy=args.legacy,
        )
        try:
            invoke = study_client(process, project)
            assert invoke("get_study")["structuredContent"]["items"][0]["next"] == "ANALYZE"
            assert invoke("run_trial", trial=1)["isError"]
            assert invoke("supervise_trial", trial=0)["isError"]
            assert invoke("analyze_study")["structuredContent"]["reported"] == 1
            assert invoke("plot_study")["structuredContent"]["chart"]
            study.close(peer.home, study_key)
            assert invoke("get_study")["isError"]
        finally:
            finish_client(process)
    print(
        "Codex stdio verified 2 static + 22 live + 5 study tools, synthetic preparation, "
        "denial, rejection and all revocations. No model turn."
    )


if __name__ == "__main__":
    main()
