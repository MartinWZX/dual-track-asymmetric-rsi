"""M9 AST-whitelisted and EVOLVE-BLOCK bounded patch engine (R-M9-AST)."""

from __future__ import annotations

import ast
import contextlib
import io
import os
import subprocess
import tempfile
import tokenize
import unicodedata
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from src.contracts.exceptions import PatchValidationError
from src.contracts.redactor import contains_sensitive_data
from src.contracts.schemas.hypothesis import FileEditProposal, PatchApplyResult

PY_START_MARKER: str = "# EVOLVE-BLOCK-START"
PY_END_MARKER: str = "# EVOLVE-BLOCK-END"
MD_START_MARKER: str = "<!-- EVOLVE-BLOCK-START -->"
MD_END_MARKER: str = "<!-- EVOLVE-BLOCK-END -->"
MAX_MD_EVOLVE_BYTES: int = 65_536
MAX_PY_EVOLVE_BYTES: int = 131_072
_GIT_TIMEOUT_SEC: float = 30.0

ALLOWED_STDLIB_IMPORTS: frozenset[str] = frozenset(
    {
        "math",
        "random",
        "statistics",
        "functools",
        "itertools",
        "collections",
        "dataclasses",
        "typing",
        "enum",
        "json",
        "copy",
        "re",
        "bisect",
        "heapq",
    }
)

ALLOWED_ML_IMPORTS: frozenset[str] = frozenset(
    {
        "torch",
        "torch.nn",
        "torch.nn.functional",
        "torch.nn.init",
        "torch.optim",
        "torch.optim.lr_scheduler",
        "torch.amp",
        "torch.linalg",
        "numpy",
        "numpy.linalg",
        "numpy.random",
    }
)

ALLOWED_IMPORTS: frozenset[str] = ALLOWED_STDLIB_IMPORTS | ALLOWED_ML_IMPORTS

ALLOWED_MAGIC_METHODS: frozenset[str] = frozenset(
    {
        "__init__",
        "__call__",
        "__len__",
        "__getitem__",
        "__repr__",
    }
)

BANNED_ATTR_NAMES: frozenset[str] = frozenset(
    {
        "os",
        "sys",
        "subprocess",
        "shutil",
        "pathlib",
        "io",
        "builtins",
        "importlib",
        "ctypes",
        "socket",
        "urllib",
        "http",
        "pickle",
        "hub",
        "utils",
        "model_zoo",
        "ops",
        "fx",
        "compiler",
        "cpp_extension",
        "serialization",
        "distributed",
        "ctypeslib",
        "f2py",
        "testing",
        "package",
        "jit",
        "codecs",
        "inspect",
        "gc",
        "linecache",
        "runpy",
        "pdb",
        "signal",
        "threading",
        "multiprocessing",
        "asyncio",
        "tempfile",
        "glob",
        "fnmatch",
        "posix",
        "nt",
        "modules",
        "onnx",
        "export",
        "profiler",
        "storage",
        "DataSource",
        "lib",
        "npyio",
        "UntypedStorage",
        "library",
        "dynamo",
        "inductor",
        "gi_frame",
        "gi_code",
        "gi_yieldfrom",
        "cr_frame",
        "cr_code",
        "ag_frame",
        "ag_code",
        "f_globals",
        "f_locals",
        "f_builtins",
        "f_back",
        "f_code",
        "tb_frame",
        "tb_next",
        "co_consts",
        "co_names",
        "format",
        "format_map",
        "mro",
        "subclasses",
        "get_type_hints",
        "eval_type_backport",
        "ForwardRef",
        "operator",
        "attrgetter",
        "methodcaller",
        "types",
        "CodeType",
        "FunctionType",
        "FrameType",
        "ModuleType",
        "warnings",
        "abc",
        "contextlib",
        "copyreg",
        "weakref",
        "traceback",
        "reprlib",
        "tokenize",
        "ast",
        "dis",
        "marshal",
        "shelve",
        "sqlite3",
        "keyword",
    }
)

BANNED_IO_METHODS: frozenset[str] = frozenset(
    {
        "load",
        "save",
        "dump",
        "savez",
        "savez_compressed",
        "load_inline",
        "load_state_dict_from_url",
        "load_url",
        "compile",
        "fromfile",
        "from_file",
        "fromregex",
        "recfromtxt",
        "recfromcsv",
        "tofile",
        "loadtxt",
        "savetxt",
        "genfromtxt",
        "memmap",
        "system",
        "popen",
        "export_chrome_trace",
    }
)

_BANNED_CALL_NAMES: frozenset[str] = frozenset(
    {
        "__import__",
        "eval",
        "exec",
        "compile",
        "open",
        "breakpoint",
        "input",
        "globals",
        "locals",
        "vars",
        "dir",
        "setattr",
        "delattr",
    }
)

_RESTRICTED_CALL_NAMES: frozenset[str] = frozenset({"type", "getattr", "hasattr"})

_FORBIDDEN_AST_NODES: tuple[type[ast.AST], ...] = (
    ast.Global,
    ast.Nonlocal,
    ast.Delete,
    ast.AsyncFunctionDef,
    ast.AsyncFor,
    ast.AsyncWith,
    ast.Await,
    ast.Del,
)

_ALLOWED_AST_NODE_TYPES: tuple[type[ast.AST], ...] = tuple(
    cls
    for cls in (
        ast.FunctionDef,
        ast.ClassDef,
        ast.Return,
        ast.Assign,
        ast.AugAssign,
        ast.AnnAssign,
        ast.For,
        ast.While,
        ast.If,
        ast.With,
        ast.Match,
        ast.Raise,
        ast.Try,
        getattr(ast, "TryStar", None),
        ast.Assert,
        ast.Import,
        ast.ImportFrom,
        ast.Expr,
        ast.Pass,
        ast.Break,
        ast.Continue,
        getattr(ast, "TypeAlias", None),
        ast.BoolOp,
        ast.NamedExpr,
        ast.BinOp,
        ast.UnaryOp,
        ast.Lambda,
        ast.IfExp,
        ast.Dict,
        ast.Set,
        ast.ListComp,
        ast.SetComp,
        ast.DictComp,
        ast.GeneratorExp,
        ast.Yield,
        ast.YieldFrom,
        ast.Compare,
        ast.Call,
        ast.FormattedValue,
        ast.JoinedStr,
        ast.Constant,
        ast.Attribute,
        ast.Subscript,
        ast.Starred,
        ast.Name,
        ast.List,
        ast.Tuple,
        ast.Slice,
        ast.Load,
        ast.Store,
        ast.And,
        ast.Or,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.MatMult,
        ast.Div,
        ast.Mod,
        ast.Pow,
        ast.LShift,
        ast.RShift,
        ast.BitOr,
        ast.BitXor,
        ast.BitAnd,
        ast.FloorDiv,
        ast.Invert,
        ast.Not,
        ast.UAdd,
        ast.USub,
        ast.Eq,
        ast.NotEq,
        ast.Lt,
        ast.LtE,
        ast.Gt,
        ast.GtE,
        ast.Is,
        ast.IsNot,
        ast.In,
        ast.NotIn,
        ast.comprehension,
        ast.ExceptHandler,
        ast.arguments,
        ast.arg,
        ast.keyword,
        ast.alias,
        ast.withitem,
        ast.match_case,
        ast.MatchValue,
        ast.MatchSingleton,
        ast.MatchSequence,
        ast.MatchMapping,
        ast.MatchClass,
        ast.MatchStar,
        ast.MatchAs,
        ast.MatchOr,
        getattr(ast, "TypeVar", None),
        getattr(ast, "ParamSpec", None),
        getattr(ast, "TypeVarTuple", None),
    )
    if cls is not None
)


def _find_py_marker_lines(source: str) -> tuple[int, int]:
    """Locate unique 0-indent pure-comment EVOLVE-BLOCK markers via tokenize."""
    start_lines: list[int] = []
    end_lines: list[int] = []
    non_trivia_lines: set[int] = set()

    ignored_tok_types = {
        tokenize.ENCODING,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }

    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError) as exc:
        raise PatchValidationError(f"Python tokenization failed: {exc}") from exc

    for tok in tokens:
        if tok.type == tokenize.COMMENT:
            stripped = tok.string.strip()
            if stripped == PY_START_MARKER:
                if tok.start[1] != 0 or tok.string != PY_START_MARKER:
                    raise PatchValidationError(
                        f"Marker {PY_START_MARKER} must be 0-indent pure comment on line "
                        f"{tok.start[0]}"
                    )
                start_lines.append(tok.start[0])
            elif stripped == PY_END_MARKER:
                if tok.start[1] != 0 or tok.string != PY_END_MARKER:
                    raise PatchValidationError(
                        f"Marker {PY_END_MARKER} must be 0-indent pure comment on line "
                        f"{tok.start[0]}"
                    )
                end_lines.append(tok.start[0])
            else:
                non_trivia_lines.add(tok.start[0])
        elif tok.type not in ignored_tok_types:
            non_trivia_lines.add(tok.start[0])

    if len(start_lines) != 1 or len(end_lines) != 1:
        raise PatchValidationError(
            f"Expected exactly 1 {PY_START_MARKER} and 1 {PY_END_MARKER}, "
            f"found {len(start_lines)} start and {len(end_lines)} end"
        )

    start_line = start_lines[0]
    end_line = end_lines[0]
    if start_line >= end_line:
        raise PatchValidationError(
            f"{PY_START_MARKER} (line {start_line}) must precede {PY_END_MARKER} (line {end_line})"
        )
    if start_line in non_trivia_lines or end_line in non_trivia_lines:
        raise PatchValidationError("EVOLVE-BLOCK marker lines must not contain other code/tokens")

    raw_lines = source.splitlines()
    if raw_lines[start_line - 1] != PY_START_MARKER:
        raise PatchValidationError(
            f"Line {start_line} must equal exact {PY_START_MARKER!r}"
        )
    if raw_lines[end_line - 1] != PY_END_MARKER:
        raise PatchValidationError(
            f"Line {end_line} must equal exact {PY_END_MARKER!r}"
        )
    return start_line, end_line


def _normalize_ident(name: str) -> str:
    return unicodedata.normalize("NFKC", name)


def _validate_identifier(name: str, *, allow_single_underscore: bool = True) -> None:
    norm = _normalize_ident(name)
    if norm in _BANNED_CALL_NAMES or norm in BANNED_ATTR_NAMES:
        raise PatchValidationError(f"Disallowed identifier {name!r} inside EVOLVE-BLOCK")
    if norm.startswith("_") and not (allow_single_underscore and norm == "_"):
        raise PatchValidationError(f"Underscore-prefixed identifier {name!r} is forbidden")


def _validate_import_node(node: ast.Import | ast.ImportFrom) -> None:
    banned_alias_targets = BANNED_ATTR_NAMES | BANNED_IO_METHODS | _BANNED_CALL_NAMES
    if isinstance(node, ast.Import):
        for alias in node.names:
            norm_name = _normalize_ident(alias.name)
            if norm_name == "*" or norm_name not in ALLOWED_IMPORTS:
                raise PatchValidationError(f"Import {alias.name!r} is not whitelisted")
            if norm_name.startswith("_") or norm_name in banned_alias_targets:
                raise PatchValidationError(f"Import target {alias.name!r} is forbidden")
            if alias.asname is not None:
                norm_as = _normalize_ident(alias.asname)
                if (
                    not norm_as
                    or norm_as.startswith("_")
                    or norm_as in banned_alias_targets
                    or norm_as in _RESTRICTED_CALL_NAMES
                ):
                    raise PatchValidationError(f"Import alias {alias.asname!r} is forbidden")
        return

    if node.level != 0:
        raise PatchValidationError("Relative imports are forbidden inside EVOLVE-BLOCK")
    if node.module is None or _normalize_ident(node.module) not in ALLOWED_IMPORTS:
        raise PatchValidationError(f"ImportFrom module {node.module!r} is not whitelisted")
    for alias in node.names:
        norm_name = _normalize_ident(alias.name)
        if norm_name == "*":
            raise PatchValidationError("Wildcard imports are forbidden inside EVOLVE-BLOCK")
        if norm_name.startswith("_") or norm_name in banned_alias_targets:
            raise PatchValidationError(
                f"Imported symbol {alias.name!r} from {node.module!r} is forbidden"
            )
        if alias.asname is not None:
            norm_as = _normalize_ident(alias.asname)
            if (
                not norm_as
                or norm_as.startswith("_")
                or norm_as in banned_alias_targets
                or norm_as in _RESTRICTED_CALL_NAMES
            ):
                raise PatchValidationError(f"Import alias {alias.asname!r} is forbidden")


def _validate_restricted_call(call: ast.Call, fn_name: str) -> None:
    if call.keywords:
        raise PatchValidationError(f"Keyword arguments forbidden in {fn_name}()")
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        raise PatchValidationError(f"Starred arguments forbidden in {fn_name}()")

    if fn_name == "type":
        if len(call.args) != 1:
            raise PatchValidationError("type() is only permitted with exactly 1 positional arg")
        return

    expected_lens = (2, 3) if fn_name == "getattr" else (2,)
    if len(call.args) not in expected_lens:
        raise PatchValidationError(f"{fn_name}() received invalid positional arg count")
    attr_arg = call.args[1]
    if not isinstance(attr_arg, ast.Constant) or not isinstance(attr_arg.value, str):
        raise PatchValidationError(f"{fn_name}() 2nd argument must be a string literal")
    attr_name = attr_arg.value
    if (
        not attr_name
        or attr_name.startswith("_")
        or attr_name in (BANNED_ATTR_NAMES | BANNED_IO_METHODS | _BANNED_CALL_NAMES)
    ):
        raise PatchValidationError(f"{fn_name}() attribute {attr_name!r} is forbidden")


def _is_zero_arg_super_init(attr_node: ast.Attribute, parent: ast.AST | None) -> bool:
    if attr_node.attr != "__init__":
        return False
    if not (isinstance(parent, ast.Call) and parent.func is attr_node):
        return False
    recv = attr_node.value
    if not isinstance(recv, ast.Call):
        return False
    return (
        isinstance(recv.func, ast.Name)
        and recv.func.id == "super"
        and len(recv.args) == 0
        and len(recv.keywords) == 0
    )


def _validate_ast_subtree(node: ast.AST, *, parent: ast.AST | None, in_class: bool) -> None:
    if isinstance(node, _FORBIDDEN_AST_NODES):
        raise PatchValidationError(f"Forbidden AST construct {type(node).__name__}")
    if not isinstance(node, _ALLOWED_AST_NODE_TYPES):
        raise PatchValidationError(f"Unwhitelisted AST construct {type(node).__name__}")

    if isinstance(node, (ast.Import, ast.ImportFrom)):
        _validate_import_node(node)
        return

    if isinstance(node, ast.FunctionDef):
        if node.name.startswith("_"):
            if not (in_class and node.name in ALLOWED_MAGIC_METHODS):
                raise PatchValidationError(
                    f"Method/function name {node.name!r} is not permitted in EVOLVE-BLOCK"
                )
        elif node.name in (_BANNED_CALL_NAMES | BANNED_ATTR_NAMES | _RESTRICTED_CALL_NAMES):
            raise PatchValidationError(f"Disallowed function name {node.name!r}")
        for child in (
            *node.decorator_list,
            node.args,
            *([node.returns] if node.returns is not None else ()),
            *getattr(node, "type_params", ()),
            *node.body,
        ):
            _validate_ast_subtree(child, parent=node, in_class=False)
        return

    if isinstance(node, ast.ClassDef):
        _validate_identifier(node.name, allow_single_underscore=False)
        if node.name in _RESTRICTED_CALL_NAMES:
            raise PatchValidationError(f"Disallowed class name {node.name!r}")
        for child in (*node.bases, *node.keywords, *node.decorator_list):
            _validate_ast_subtree(child, parent=node, in_class=False)
        for child in getattr(node, "type_params", ()):
            _validate_ast_subtree(child, parent=node, in_class=False)
        for stmt in node.body:
            _validate_ast_subtree(stmt, parent=node, in_class=True)
        return

    if isinstance(node, ast.Attribute):
        norm_attr = _normalize_ident(node.attr)
        if norm_attr in BANNED_IO_METHODS or norm_attr in BANNED_ATTR_NAMES:
            raise PatchValidationError(f"Forbidden attribute {node.attr!r}")
        if norm_attr.startswith("_") and not _is_zero_arg_super_init(node, parent):
            raise PatchValidationError(f"Underscore-prefixed attribute {node.attr!r} is forbidden")
    elif isinstance(node, ast.Name):
        norm_id = _normalize_ident(node.id)
        if norm_id in _RESTRICTED_CALL_NAMES:
            if not (isinstance(parent, ast.Call) and parent.func is node):
                raise PatchValidationError(
                    f"Reference to {node.id!r} outside direct call is forbidden"
                )
            _validate_restricted_call(parent, norm_id)
        else:
            _validate_identifier(node.id, allow_single_underscore=True)
    elif isinstance(node, ast.Subscript):
        slice_node = node.slice
        if (
            isinstance(slice_node, ast.Constant)
            and isinstance(slice_node.value, str)
            and slice_node.value.startswith("__")
        ):
            raise PatchValidationError(
                f"Dunder subscript key {slice_node.value!r} is forbidden"
            )
        if isinstance(slice_node, ast.Tuple):
            for elt in slice_node.elts:
                if (
                    isinstance(elt, ast.Constant)
                    and isinstance(elt.value, str)
                    and elt.value.startswith("__")
                ):
                    raise PatchValidationError(
                        f"Dunder subscript key {elt.value!r} is forbidden"
                    )
    elif isinstance(node, ast.MatchClass):
        for kwd_attr in node.kwd_attrs:
            if kwd_attr.startswith("_") or kwd_attr in (BANNED_ATTR_NAMES | BANNED_IO_METHODS):
                raise PatchValidationError(
                    f"Forbidden MatchClass keyword attribute {kwd_attr!r}"
                )
    elif isinstance(node, ast.MatchAs) and node.name is not None:
        _validate_identifier(node.name, allow_single_underscore=True)
    elif isinstance(node, ast.MatchMapping) and node.rest is not None:
        _validate_identifier(node.rest, allow_single_underscore=True)
    elif (isinstance(node, (ast.MatchStar, ast.ExceptHandler))) and node.name is not None:
        _validate_identifier(node.name, allow_single_underscore=True)
    elif isinstance(node, ast.arg) and node.arg in _BANNED_CALL_NAMES:
        raise PatchValidationError(f"Disallowed parameter name {node.arg!r}")

    for child in ast.iter_child_nodes(node):
        _validate_ast_subtree(child, parent=node, in_class=False)


def _validate_py_ast(new_source: str, start_line: int, end_line: int) -> None:
    try:
        tree = ast.parse(new_source)
    except SyntaxError as exc:
        raise PatchValidationError(f"Python syntax error in patched file: {exc}") from exc

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        end_lineno = getattr(node, "end_lineno", None)
        if lineno in (start_line, end_line) or end_lineno in (start_line, end_line):
            raise PatchValidationError(
                f"AST node {type(node).__name__} touches EVOLVE-BLOCK boundary line"
            )

    evolved_stmts: list[ast.stmt] = []
    for stmt in tree.body:
        if stmt.end_lineno is None:
            raise PatchValidationError("Top-level statement missing end_lineno")
        if stmt.end_lineno < start_line:
            continue
        if stmt.lineno > end_line:
            continue
        if stmt.lineno > start_line and stmt.end_lineno < end_line:
            evolved_stmts.append(stmt)
            continue
        raise PatchValidationError(
            f"Top-level statement {type(stmt).__name__} spans EVOLVE-BLOCK boundary"
        )

    for stmt in evolved_stmts:
        _validate_ast_subtree(stmt, parent=tree, in_class=False)


class PatchEngine:
    """M9 AST-whitelisted, EVOLVE-BLOCK bounded, atomic patch engine."""

    def _resolve_safe_target(
        self,
        island_root: Path,
        target_file: str,
        allowed_files: Sequence[str],
    ) -> tuple[Path, str]:
        if target_file not in allowed_files:
            raise PatchValidationError(f"Target file {target_file!r} is not in axis whitelist")
        if "\\" in target_file:
            raise PatchValidationError(f"Backslashes are forbidden in target_file: {target_file!r}")
        posix = PurePosixPath(target_file)
        if posix.is_absolute() or ".." in posix.parts or "." in posix.parts:
            raise PatchValidationError(f"Path traversal forbidden in target_file: {target_file!r}")

        island_root_resolved = island_root.resolve()
        candidate = island_root / posix
        curr = candidate
        while curr != island_root:
            if curr.is_symlink():
                raise PatchValidationError(f"Symlink target or parent forbidden: {target_file!r}")
            if curr.parent == curr:
                break
            curr = curr.parent

        resolved = candidate.resolve()
        if not resolved.is_relative_to(island_root_resolved) or resolved == island_root_resolved:
            raise PatchValidationError(f"Target file escapes island root: {target_file!r}")
        if not resolved.exists() or not resolved.is_file():
            raise PatchValidationError(f"Target file does not exist: {target_file!r}")
        if resolved.suffix not in {".py", ".md"}:
            raise PatchValidationError(f"Unsupported file extension {resolved.suffix!r}")
        return resolved, posix.as_posix()

    def _prepare_py_source(self, original_text: str, edit_body: str, target_path: Path) -> str:
        try:
            encoded = edit_body.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise PatchValidationError("Python evolve block contains invalid UTF-8") from exc
        if not edit_body.strip():
            raise PatchValidationError("Python evolve block cannot be empty")
        if len(encoded) > MAX_PY_EVOLVE_BYTES:
            raise PatchValidationError(
                f"Python evolve block exceeds {MAX_PY_EVOLVE_BYTES} bytes"
            )
        sensitive = contains_sensitive_data(edit_body)
        if sensitive:
            raise PatchValidationError(
                f"Sensitive content blocked in Python evolve block: {', '.join(sensitive)}"
            )
        if "\r" in edit_body:
            normalized_body = edit_body.replace("\r\n", "\n")
            if "\r" in normalized_body:
                raise PatchValidationError("Carriage return forbidden in Python evolve block")
        else:
            normalized_body = edit_body
        if PY_START_MARKER in normalized_body or PY_END_MARKER in normalized_body:
            raise PatchValidationError("EVOLVE-BLOCK markers cannot appear inside proposed body")

        orig_start, orig_end = _find_py_marker_lines(original_text)
        orig_lines = original_text.splitlines(keepends=True)
        prefix = "".join(orig_lines[:orig_start])
        suffix = "".join(orig_lines[orig_end - 1 :])
        body_block = normalized_body if normalized_body.endswith("\n") else f"{normalized_body}\n"
        new_source = f"{prefix}{body_block}{suffix}"

        new_start, new_end = _find_py_marker_lines(new_source)
        new_lines = new_source.splitlines(keepends=True)
        if (
            new_start != orig_start
            or new_lines[:new_start] != orig_lines[:orig_start]
            or new_lines[new_end - 1 :] != orig_lines[orig_end - 1 :]
        ):
            raise PatchValidationError("EVOLVE-BLOCK exterior lines mutated unexpectedly")

        _validate_py_ast(new_source, new_start, new_end)
        try:
            compile(new_source, str(target_path), "exec")
        except (SyntaxError, ValueError, TypeError) as exc:
            raise PatchValidationError(f"compile() dry-run failed: {exc}") from exc
        return new_source

    def _find_md_markers(self, text: str) -> tuple[int, int]:
        if text.count(MD_START_MARKER) != 1 or text.count(MD_END_MARKER) != 1:
            raise PatchValidationError("Markdown file must contain unique EVOLVE-BLOCK markers")
        lines = text.splitlines()
        start_indices = [i + 1 for i, line in enumerate(lines) if line.strip() == MD_START_MARKER]
        end_indices = [i + 1 for i, line in enumerate(lines) if line.strip() == MD_END_MARKER]
        if len(start_indices) != 1 or len(end_indices) != 1:
            raise PatchValidationError(
                "Markdown EVOLVE-BLOCK markers must occupy standalone lines"
            )
        if lines[start_indices[0] - 1] != MD_START_MARKER or (
            lines[end_indices[0] - 1] != MD_END_MARKER
        ):
            raise PatchValidationError("Markdown EVOLVE-BLOCK markers must be exact lines")
        if start_indices[0] >= end_indices[0]:
            raise PatchValidationError("Markdown EVOLVE-BLOCK-START must precede END")
        return start_indices[0], end_indices[0]

    def _prepare_md_source(self, original_text: str, edit_body: str) -> str:
        try:
            encoded = edit_body.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise PatchValidationError("Markdown evolve block contains invalid UTF-8") from exc
        if not edit_body.strip():
            raise PatchValidationError("Markdown evolve block cannot be empty")
        if len(encoded) > MAX_MD_EVOLVE_BYTES:
            raise PatchValidationError(
                f"Markdown evolve block exceeds {MAX_MD_EVOLVE_BYTES} bytes"
            )
        if MD_START_MARKER in edit_body or MD_END_MARKER in edit_body:
            raise PatchValidationError("EVOLVE-BLOCK markers cannot appear inside markdown body")
        sensitive = contains_sensitive_data(edit_body)
        if sensitive:
            raise PatchValidationError(
                f"Sensitive content blocked in markdown evolve block: {', '.join(sensitive)}"
            )
        normalized_body = edit_body.replace("\r\n", "\n")
        if "\r" in normalized_body:
            raise PatchValidationError("Carriage return forbidden in markdown evolve block")

        orig_start, orig_end = self._find_md_markers(original_text)
        orig_lines = original_text.splitlines(keepends=True)
        prefix = "".join(orig_lines[:orig_start])
        suffix = "".join(orig_lines[orig_end - 1 :])
        body_block = normalized_body if normalized_body.endswith("\n") else f"{normalized_body}\n"
        new_source = f"{prefix}{body_block}{suffix}"

        new_start, new_end = self._find_md_markers(new_source)
        new_lines = new_source.splitlines(keepends=True)
        if (
            new_start != orig_start
            or new_lines[:new_start] != orig_lines[:orig_start]
            or new_lines[new_end - 1 :] != orig_lines[orig_end - 1 :]
        ):
            raise PatchValidationError("Markdown EVOLVE-BLOCK exterior mutated unexpectedly")
        return new_source

    def apply_patch(
        self,
        island_root: Path,
        edit: FileEditProposal,
        allowed_files: Sequence[str],
    ) -> PatchApplyResult:
        """Validate, atomically write, and commit an EVOLVE-BLOCK edit inside island_root."""
        resolved_target, rel_posix = self._resolve_safe_target(
            island_root,
            edit.target_file,
            allowed_files,
        )
        original_bytes = resolved_target.read_bytes()
        try:
            original_text = original_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise PatchValidationError(f"Target file {rel_posix!r} is not valid UTF-8") from exc

        if resolved_target.suffix == ".py":
            new_source = self._prepare_py_source(
                original_text,
                edit.evolve_block_content,
                resolved_target,
            )
        else:
            new_source = self._prepare_md_source(original_text, edit.evolve_block_content)

        if new_source == original_text:
            raise PatchValidationError(f"Patch to {rel_posix!r} produces no changes")

        pre_head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=island_root,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_GIT_TIMEOUT_SEC,
        )
        pre_head = pre_head_proc.stdout.strip() if pre_head_proc.returncode == 0 else None

        tmp_path: Path | None = None
        try:
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{resolved_target.name}.",
                suffix=".tmp",
                dir=str(resolved_target.parent),
            )
            tmp_path = Path(tmp_name)
            with os.fdopen(fd, "wb") as handle:
                handle.write(new_source.encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, resolved_target)
            tmp_path = None

            subprocess.run(
                ["git", "add", "--", rel_posix],
                cwd=island_root,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_GIT_TIMEOUT_SEC,
            )
            subprocess.run(
                ["git", "commit", "--only", "-m", f"patch: {rel_posix}", "--", rel_posix],
                cwd=island_root,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_GIT_TIMEOUT_SEC,
            )
            head_proc = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=island_root,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_GIT_TIMEOUT_SEC,
            )
        except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
            if pre_head:
                subprocess.run(
                    ["git", "reset", "--hard", pre_head],
                    cwd=island_root,
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=_GIT_TIMEOUT_SEC,
                )
            resolved_target.write_bytes(original_bytes)
            subprocess.run(
                ["git", "reset", "--", rel_posix],
                cwd=island_root,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_GIT_TIMEOUT_SEC,
            )
            detail = (
                exc.stderr.strip()
                if isinstance(exc, subprocess.CalledProcessError)
                else str(exc)
            )
            raise PatchValidationError(f"Atomic patch commit failed: {detail}") from exc

        return PatchApplyResult(
            applied=True,
            target_file=rel_posix,
            new_commit_hash=head_proc.stdout.strip(),
        )


__all__ = [
    "ALLOWED_IMPORTS",
    "ALLOWED_MAGIC_METHODS",
    "ALLOWED_ML_IMPORTS",
    "ALLOWED_STDLIB_IMPORTS",
    "BANNED_ATTR_NAMES",
    "BANNED_IO_METHODS",
    "PatchEngine",
]
