"""Operator-only local conversion. Never contact a controller or auto-import files."""

from __future__ import annotations

import argparse
from pathlib import Path

from ..private import Problem, Record, require
from . import series_files, trainer_history

_TRAINER = series_files.Files(
    "TRAINER", trainer_history.MAX_SOURCE, trainer_history.INDEX, trainer_history.OUTPUT
)


class _Once(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest) is not self.default:
            raise argparse.ArgumentError(self, "specify only once")
        setattr(namespace, self.dest, self.const if self.nargs == 0 else values)


CONVERTERS = ("trainer-convert", "lightning-convert", "tensorboard-convert")


def setup(parser: argparse.ArgumentParser, operation: str = "trainer-convert") -> None:
    parser.set_defaults(operation=operation)
    if operation == "tensorboard-convert":
        source = "closed, uncompressed TensorBoard event file"
        restart = "TFRecord frame N (header is frame 1, repeatable)"
        parser.description = (
            "List scalar tags or preview one local event file without importing it. "
            "Review the preview digest before writing or checking both files."
        )
        parser.add_argument(
            "--catalog",
            action=_Once,
            nargs=0,
            default=False,
            const=True,
            help="only list scalar tag numbers and hashes, without conversion options",
        )
    elif operation == "lightning-convert":
        source = "metrics.csv"
        restart = "physical CSV line N (header is line 1, repeatable)"
        parser.description = (
            "Preview a local Lightning CSV without importing it. "
            "Review the digest before writing or checking both files."
        )
    else:
        source = "trainer_state.json"
        restart = "log_history record N (1-based, repeatable)"
    parser.add_argument("--file", action=_Once, type=Path, required=True, help=f"local {source}")
    if operation != "trainer-convert":
        keys = "scalar tag numbers" if operation == "tensorboard-convert" else "columns"
        parser.add_argument(
            "--map",
            dest="mappings",
            action="append",
            metavar="N:SPLIT:METRIC",
            help=f"replace defaults with the given 1-based {keys}, e.g. 3:val:loss (repeatable)",
        )
    parser.add_argument(
        "--restart-at",
        action="append",
        type=int,
        default=[],
        metavar="N",
        help=f"start a segment at {restart}",
    )
    parser.add_argument(
        "--omit-zero-lr",
        action=_Once,
        nargs=0,
        default=False,
        const=True,
        help="omit and count only exact zero learning rates",
    )
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument("--out", action=_Once, type=Path, help="new private directory")
    destination.add_argument(
        "--verify", action=_Once, type=Path, metavar="DIR", help="check both files read-only"
    )
    parser.add_argument(
        "--accept", action=_Once, help="reviewed preview.digest for --out or --verify"
    )


def run(ns: argparse.Namespace) -> Record:
    require(ns.out is None or ns.verify is None, "INVALID_REQUEST")
    require((ns.out is None and ns.verify is None) == (ns.accept is None), "INVALID_REQUEST")
    if ns.operation == "tensorboard-convert":
        if ns.catalog:
            require(
                ns.mappings is None
                and not ns.restart_at
                and not ns.omit_zero_lr
                and ns.accept is None,
                "INVALID_REQUEST",
            )
        from . import tensorboard_events

        spec = series_files.Files(
            "TENSORBOARD",
            tensorboard_events.MAX_SOURCE,
            tensorboard_events.INDEX,
            tensorboard_events.OUTPUT,
        )
        mapped = tensorboard_events.convert
    elif ns.operation == "lightning-convert":
        from . import lightning_csv

        spec = series_files.Files(
            "LIGHTNING", lightning_csv.MAX_SOURCE, lightning_csv.INDEX, lightning_csv.OUTPUT
        )
        mapped = lightning_csv.convert
    else:
        require(ns.operation == "trainer-convert", "INVALID_REQUEST")
        spec = _TRAINER
        mapped = None
    try:
        source = series_files.source_path(ns.file)
        data = series_files.read(source, spec)
        if ns.operation == "tensorboard-convert" and ns.catalog:
            return dict(catalog=tensorboard_events.catalog(data))
        if mapped is not None:
            preview, files = mapped(
                data, ns.restart_at, mappings=ns.mappings, omit_zero_lr=ns.omit_zero_lr
            )
        else:
            preview, files = trainer_history.convert(
                data, ns.restart_at, omit_zero_lr=ns.omit_zero_lr
            )
        if ns.accept is None:
            return dict(preview=preview)
        require(ns.accept == preview["digest"], f"{spec.prefix}_CHANGED", 3)
        if ns.verify is not None:
            series_files.verify(series_files.destination(ns.verify), preview, files, spec)
            require(series_files.read(source, spec) == data, "INPUT_CHANGED", 3)
            return dict(preview=preview, verified=True)
        target = series_files.destination(ns.out)
        require(series_files.read(source, spec) == data, "INPUT_CHANGED", 3)
        series_files.publish(target, files, spec)
        return dict(preview=preview, written=True)
    except FileExistsError:
        error = Problem("OUTPUT_EXISTS", 3)
    except (OSError, ValueError):
        error = Problem("LOCAL_IO", 5)
    # Do not retain an OS exception containing the selected private path.
    raise error
