"""Opt-in Codex app-server smoke test. Run with the development Python and a clean wheel.

Only the local Codex stdio client receives a synthetic brief. No model turn is made.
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


def client(root, exe, python, controller, key):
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
    options = ["-I", "-B", "-m", "labmoor", "--home", str(controller), "agent", "--brief", key]
    config = f"""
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
[mcp_servers.labmoor]
command = {json.dumps(str(python))}
args = {json.dumps(options)}
enabled_tools = ["labmoor_status","labmoor_result"]
startup_timeout_sec = 25
tool_timeout_sec = 10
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


def interop(process, project, revoke):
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
        deadline = time.monotonic() + 45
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
    servers = [r for r in status["data"] if r.get("name") == "labmoor"]
    assert len(servers) == 1 and set(servers[0]["tools"]) == {"labmoor_status", "labmoor_result"}

    def tool(name, args, n):
        params = dict(threadId=thread, server="labmoor", tool=name, arguments=args)
        return rpc("mcpServer/tool/call", params, n)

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


def main():
    if not __debug__:
        raise RuntimeError("Run without optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", type=Path, required=True, help="trusted local Codex executable")
    parser.add_argument(
        "--python", type=Path, required=True, help="Python with a tested LabMoor wheel"
    )
    args = parser.parse_args()
    assert args.codex.is_file() and args.python.is_file()

    repo = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(repo / "src"), str(repo / "tests")]
    from test_agent_briefs import issue, sample
    from test_research_control import Local

    from labmoor import transport
    from labmoor.agent import sharing

    with tempfile.TemporaryDirectory(prefix="labmoor-client-") as folder:
        root = Path(folder).resolve()
        peer = Local(root)
        with patch.object(transport, "_run", side_effect=peer.receive):
            peer.setup()
            key = issue(peer.home, sample(peer), True)
        process, project = client(
            root, args.codex.absolute(), args.python.absolute(), peer.home, key
        )
        try:
            interop(process, project, lambda: sharing.revoke(peer.home, key))
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
                raise
        assert process.returncode == 0
    print("Codex stdio verified 2 tools, 2 synthetic results and revocation. No model turn.")


if __name__ == "__main__":
    main()
