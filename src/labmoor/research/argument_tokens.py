"""Read a bounded subset of argparse declarations as tokens. Never load a project module."""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterator
from dataclasses import dataclass

from ..private import Problem, require

MAX_BYTES = 96 * 1024
MAX_TOKENS = 16_384
MAX_FLAGS = 128
LIMIT = "SOURCE_LIMIT"
UNKNOWN = "UNSUPPORTED"
_OPTION = re.compile(r"""(['"])(--[A-Za-z][A-Za-z0-9_-]{0,47}|-[A-Za-z0-9])\1""")
_ENCODING = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-_.a-zA-Z0-9]+)")
Scope = tuple[int, ...]
Words = list[str]


@dataclass(frozen=True)
class Declaration:
    names: tuple[str, ...]
    line: int
    kind: str
    required: bool


def _statements(data: bytes) -> Iterator[tuple[Scope, int, Words]]:
    require(len(data) <= MAX_BYTES, LIMIT)
    for line in data.removeprefix(b"\xef\xbb\xbf").split(b"\n", 2)[:2]:
        mark = _ENCODING.match(line)
        if mark:
            require(mark[1].lower() in (b"utf-8", b"utf8", b"utf_8"), UNKNOWN)
    source = io.StringIO(data.decode("utf-8-sig"), newline=None)
    group: list[int] = []
    words: Words = []
    start = 0
    for index, token in enumerate(tokenize.generate_tokens(source.readline)):
        require(index < MAX_TOKENS, LIMIT)
        if token.type == tokenize.INDENT:
            group.append(index)
        elif token.type == tokenize.DEDENT:
            require(group, UNKNOWN)
            group.pop()
        elif token.type in (tokenize.ENDMARKER, tokenize.NEWLINE):
            if words:
                yield tuple(group), start, words
            words = []
        elif token.type not in (tokenize.NL, tokenize.COMMENT):
            require(token.type != tokenize.ERRORTOKEN, UNKNOWN)
            if not words:
                start = token.start[0]
            words.append(token.string)
            require(len(words) <= 512 and len(group) <= 64, LIMIT)


def _split(args: Words) -> list[Words]:
    """Split only at top-level commas. Do not interpret values, defaults or escapes."""
    parts: list[Words] = []
    stack: list[str] = []
    start = 0
    pairs = {"(": ")", "[": "]", "{": "}"}
    for index, word in enumerate(args):
        if word in pairs:
            stack.append(pairs[word])
        elif word in pairs.values():
            require(stack and stack.pop() == word, UNKNOWN)
        elif word == "," and not stack:
            require(index > start, UNKNOWN)
            parts.append(args[start:index])
            start = index + 1
    require(not stack, UNKNOWN)
    if start < len(args):
        parts.append(args[start:])
    return parts


def _declaration(line: int, args: Words) -> Declaration | None:
    flags: list[str] = []
    keys: dict[str, Words] = {}
    for part in _split(args):
        if len(part) == 1 and not keys and (match := _OPTION.fullmatch(part[0])):
            flags.append(match[2])
        elif len(part) >= 3 and part[1] == "=" and part[0].isidentifier() and part[0] not in keys:
            keys[part[0]] = part[2:]
        else:
            return None
    if not flags or len(flags) > 8:
        return None
    kind = "custom"
    if keys.keys() <= {"type", "default", "help", "metavar", "required", "dest", "action"}:
        mode = keys.get("action", [])
        names = keys.get("type", ["str"])
        if not mode and len(names) == 1:
            kind = {"int": "integer", "float": "real", "str": "text"}.get(names[0], "custom")
        elif (
            "type" not in keys
            and len(mode) == 1
            and mode[0] in ("'store_true'", '"store_true"', "'store_false'", '"store_false"')
        ):
            kind = "flag"
    required = keys.get("required", ["False"])
    if required not in (["True"], ["False"]):
        kind = "custom"
    return Declaration(tuple(flags), line, kind, required == ["True"])


def _parser(data: bytes) -> tuple[str, tuple[Declaration, ...]]:
    modules: dict[str, Scope] = {}
    factories: dict[str, Scope] = {}
    bind: tuple[str, Scope] | None = None
    flags: set[str] = set()
    found: list[Declaration] = []
    limited = False
    for group, line, words in _statements(data):
        if words == ["import", "argparse"]:
            modules["argparse"] = group
        elif len(words) == 4 and words[:3] == ["import", "argparse", "as"]:
            modules[words[3]] = group
        elif words == ["from", "argparse", "import", "ArgumentParser"]:
            factories["ArgumentParser"] = group
        elif len(words) == 6 and words[:5] == [
            "from",
            "argparse",
            "import",
            "ArgumentParser",
            "as",
        ]:
            factories[words[5]] = group
        elif (
            len(words) >= 5
            and words[1] == "="
            and words[0].isidentifier()
            and words[-1] == ")"
            and (
                (words[2] in modules and words[3:6] == [".", "ArgumentParser", "("])
                or (words[2] in factories and words[3] == "(")
            )
        ):
            require(bind is None, "MULTIPLE_PARSERS")
            module = words[3] == "."
            scope = (modules if module else factories)[words[2]]
            require(group[: len(scope)] == scope, UNKNOWN)
            # Reject a chained call or an expression after the constructor.
            options = _split(words[6:-1] if module else words[4:-1])
            require(
                not any(
                    part[0] in ("**", "*", "parents", "prefix_chars", "conflict_handler")
                    for part in options
                ),
                UNKNOWN,
            )
            bind = (words[0], group)
        elif (
            len(words) > 1
            and words[1] in ("=", ":")
            and (
                (bind and words[0] == bind[0])
                or words[0] in modules
                or words[0] in factories
                or words[0] in {"int", "float", "str"}
            )
        ):
            raise Problem(UNKNOWN)
        elif "add_argument" in words:
            if (
                bind is None
                or group != bind[1]
                or words[:4] != [bind[0], ".", "add_argument", "("]
                or words[-1] != ")"
            ):
                limited = True
                continue
            item = _declaration(line, words[4:-1])
            if item is None:
                limited = True
                continue
            require(len(found) < MAX_FLAGS, LIMIT)
            for name in item.names:
                require(name not in flags, "DUPLICATE_DECLARATION")
                flags.add(name)
            found.append(item)
            limited |= item.kind == "custom"
        elif "ArgumentParser" in words or "add_subparsers" in words:
            limited = True
    require(found, UNKNOWN)
    return ("PARTIAL" if limited else "LEXICAL"), tuple(found)


def read(data: bytes) -> tuple[str, tuple[Declaration, ...]]:
    try:
        return _parser(data)
    except Problem as exc:
        return exc.code, ()
    except (ValueError, SyntaxError, tokenize.TokenError, OverflowError, RecursionError):
        return UNKNOWN, ()
