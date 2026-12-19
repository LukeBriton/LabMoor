"""Check LabMoor scalar frames using TensorBoard in a disposable local development venv."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path


def check(ok: object) -> None:
    if not ok:
        raise ValueError("INTEROP_FAILED")


def interoperability(source: bool) -> str:
    from tensorboard import __version__
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

    base = Path(__file__).resolve().parent.parent / "src"
    if source:
        sys.path.insert(0, str(base))
    from labmoor.research import eventfiles

    expected = base if source else Path(sys.prefix)
    check(Path(eventfiles.__file__).resolve().is_relative_to(expected.resolve()))
    # Use a mixed, synthetic table only. Never read an operator's reports in this helper.
    table = (
        "experiment,section,row,stage,step,epoch,loss,accuracy,lr\r\n"
        "1,history,1,train,0,,3.25,0.125,1e-6\r\n"
        "1,history,2,train,128,,0.05,0.75,1e-6\r\n"
        "1,history,3,train,4294967297,,0,0.985,1e-7\r\n"
        "1,summary,1,test,7,,0.5,1,0.03\r\n"
        "2,history,1,,,1,-0.125,0.5,\r\n"
        "2,history,2,,,2,0.25,0.7,\r\n"
    ).encode()
    experiments = [
        dict(index=i, finished_at="2025-01-01T00:00:00+00:00", metrics=None) for i in (1, 2)
    ]
    result, files = eventfiles.build(dict(experiments=experiments), table, "0" * 64)
    expected_tags = [
        {
            "step/stage_train/loss": [3.25, 0.05, 0],
            "step/stage_train/accuracy": [0.125, 0.75, 0.985],
            "step/stage_train/lr": [1e-6, 1e-6, 1e-7],
        },
        {"epoch/loss": [-0.125, 0.25], "epoch/accuracy": [0.5, 0.7]},
    ]
    steps = [[0, 128, 4294967297], [1, 2]]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve() / "验证 结果"
        manifest = json.dumps(result).encode("ascii")
        eventfiles.publish(root, files, manifest)
        for index, event in enumerate(result["experiments"]):
            path = root / event["file"]
            check(hashlib.sha256(path.read_bytes()).hexdigest() == event["sha256"])
            reader = EventAccumulator(str(path.parent), size_guidance={"scalars": 0})
            reader.Reload()
            tags = expected_tags[index]
            check(set(reader.Tags()["scalars"]) == set(tags))
            for name, values in tags.items():
                items = reader.Scalars(name)
                check([v.step for v in items] == steps[index])
                check(all(v.wall_time == 1735689600 for v in items))
                for item, value in zip(items, values, strict=True):
                    check(math.isclose(item.value, value, rel_tol=1e-6, abs_tol=1e-12))
    return str(__version__)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--source", action="store_true", help="use the local source checkout")
    args = parser.parse_args()
    try:
        with redirect_stderr(io.StringIO()):
            version = interoperability(args.source)
    except ImportError:
        print("Install TensorBoard in a separate development venv.", file=sys.stderr)
        return 3
    except Exception as error:
        print("TensorBoard check failed.", type(error).__name__, file=sys.stderr)
        return 5
    print("TensorBoard", version, "verified two event files, five tags and 13 scalar values.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
