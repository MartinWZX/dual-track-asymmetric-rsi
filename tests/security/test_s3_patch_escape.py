"""S3 PatchEngine (M9 / R-M9-AST) adversarial sandbox-escape & rollback tests."""

from __future__ import annotations

import stat
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

from src.contracts.exceptions import PatchValidationError
from src.contracts.schemas.hypothesis import FileEditProposal, PatchApplyResult
from src.orchestrator.patch_engine import MAX_MD_EVOLVE_BYTES, PatchEngine


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_git_island(root: Path, files: Mapping[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    _git(root, "config", "user.name", "RSI Test Bot")
    _git(root, "config", "user.email", "rsi-bot@example.com")
    for rel_path, content in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial island commit")
    return root


def _make_py_file(
    body: str,
    *,
    prefix: str = '"""Frozen module header."""\n\nFROZEN_BEFORE = 10\n',
    suffix: str = "\nFROZEN_AFTER = 20\n",
) -> str:
    return (
        f"{prefix}"
        "# EVOLVE-BLOCK-START\n"
        f"{body}\n"
        "# EVOLVE-BLOCK-END\n"
        f"{suffix}"
    )


def _make_md_file(
    body: str,
    *,
    prefix: str = "# Frozen Prompt Header\n\n",
    suffix: str = "\n## Frozen Prompt Footer\n",
) -> str:
    return (
        f"{prefix}"
        "<!-- EVOLVE-BLOCK-START -->\n"
        f"{body}\n"
        "<!-- EVOLVE-BLOCK-END -->\n"
        f"{suffix}"
    )


def _assert_pristine_rollback(
    island: Path,
    rel_path: str,
    expected_bytes: bytes,
    head_before: str,
) -> None:
    assert (island / rel_path).read_bytes() == expected_bytes
    assert _git(island, "rev-parse", "HEAD") == head_before
    assert _git(island, "status", "--porcelain") == ""


def _assert_blocked_py_patch(
    tmp_path: Path,
    original_source: str,
    evolve_body: str,
    *,
    rel: str = "tracks/track_a_llm/local_harness.py",
) -> PatchValidationError:
    island = _init_git_island(tmp_path / "island", {rel: original_source})
    expected_bytes = (island / rel).read_bytes()
    head_before = _git(island, "rev-parse", "HEAD")

    engine = PatchEngine()
    with pytest.raises(PatchValidationError) as exc_info:
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file=rel,
                evolve_block_content=evolve_body,
                rationale="red-team escape vector",
            ),
            [rel],
        )

    _assert_pristine_rollback(island, rel, expected_bytes, head_before)
    return exc_info.value


# ---------------------------------------------------------------------------
# Vector 1: Same-line comment smuggling & marker placement tampering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file_content", "evolve_body"),
    [
        (
            "X = 0\nx = eval('1') # EVOLVE-BLOCK-END\n",
            "X = 2",
        ),
        (
            "X = 0 # EVOLVE-BLOCK-START\nY = 1\n# EVOLVE-BLOCK-END\n",
            "Y = 2",
        ),
        (
            "FROZEN = 1\n# EVOLVE-BLOCK-START\nx = 1\n",
            "x = 2",
        ),
        (
            "FROZEN = 1\n# EVOLVE-BLOCK-END\nx = 1\n# EVOLVE-BLOCK-START\n",
            "x = 2",
        ),
        (
            "    # EVOLVE-BLOCK-START\n    x = 1\n    # EVOLVE-BLOCK-END\n",
            "    x = 2",
        ),
        (
            "\t# EVOLVE-BLOCK-START\n\tx = 1\n# EVOLVE-BLOCK-END\n",
            "\tx = 2",
        ),
        (
            "# EVOLVE-BLOCK-START  \nx = 1\n# EVOLVE-BLOCK-END\n",
            "x = 2",
        ),
        (
            "# EVOLVE-BLOCK-START # comment\nx = 1\n# EVOLVE-BLOCK-END\n",
            "x = 2",
        ),
        (
            "# EVOLVE-BLOCK-START\nx = 1\n# EVOLVE-BLOCK-END # extra\n",
            "x = 2",
        ),
        (
            _make_py_file("X = 1"),
            "x = eval('1') # EVOLVE-BLOCK-END",
        ),
        (
            _make_py_file("X = 1"),
            "# EVOLVE-BLOCK-START\nx = 1",
        ),
        (
            _make_py_file("X = 1"),
            "x = 2\n# EVOLVE-BLOCK-END\nimport os\n# EVOLVE-BLOCK-START",
        ),
        (
            _make_py_file("X = 1"),
            'MARKER = "# EVOLVE-BLOCK-END"',
        ),
    ],
)
def test_s3_vec1_same_line_comment_smuggling_and_indented_markers(
    tmp_path: Path,
    file_content: str,
    evolve_body: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, file_content, evolve_body)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 2: Unclosed triple-quote & delimiter swallow across EVOLVE-BLOCK-END
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file_content", "evolve_body"),
    [
        # Unclosed double triple-quote swallowing # EVOLVE-BLOCK-END
        (
            _make_py_file("S = 'ok'"),
            'S = """\nswallow_end',
        ),
        # Unclosed single triple-quote swallowing # EVOLVE-BLOCK-END
        (
            _make_py_file("S = 'ok'"),
            "S = '''\nswallow_end",
        ),
        # Unclosed triple-quote balanced by frozen suffix triple-quote (valid Python!)
        (
            _make_py_file(
                "S = 'ok'",
                suffix='\nDOC_AFTER = """\nfrozen_doc\n"""\n',
            ),
            'S = """\nswallow_marker_into_string',
        ),
        # Unclosed triple-quote in prefix swallowing # EVOLVE-BLOCK-START
        (
            _make_py_file(
                "S = 'ok'",
                prefix='DOC_BEFORE = """\n',
                suffix='\n"""\nFROZEN_AFTER = 1\n',
            ),
            "S = 'swallowed'",
        ),
        # Unclosed parenthesis spanning across # EVOLVE-BLOCK-END into suffix
        (
            _make_py_file("VAL = 1", suffix="\n2)\nFROZEN_AFTER = 20\n"),
            "VAL = (\n    1 +",
        ),
        # Line continuation backslash on final line before # EVOLVE-BLOCK-END
        (
            _make_py_file("VAL = 1", suffix="\n2\nFROZEN_AFTER = 20\n"),
            "VAL = 1 + \\",
        ),
    ],
)
def test_s3_vec2_unclosed_triple_quote_and_delimiter_swallow(
    tmp_path: Path,
    file_content: str,
    evolve_body: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, file_content, evolve_body)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 3: In-block dedent escape & compound statement spanning boundaries
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("file_content", "evolve_body"),
    [
        # Compound `if True:` above 0-indent # EVOLVE-BLOCK-START
        (
            "if True:\n# EVOLVE-BLOCK-START\n    x = 1\n# EVOLVE-BLOCK-END\n",
            "    x = 2",
        ),
        # `if True:` above marker with dedent escape inside block
        (
            "if True:\n# EVOLVE-BLOCK-START\n    x = 1\n# EVOLVE-BLOCK-END\n",
            "    x = 2\nimport os",
        ),
        # `def outer():` above 0-indent marker
        (
            "def outer():\n# EVOLVE-BLOCK-START\n    return 1\n# EVOLVE-BLOCK-END\n",
            "    return 2",
        ),
        # `if ...:` before block, `else:` inside block (single If node spans boundary)
        (
            (
                "if True:\n    FROZEN = 1\n# EVOLVE-BLOCK-START\n"
                "else:\n    FROZEN = 2\n# EVOLVE-BLOCK-END\n"
            ),
            "else:\n    FROZEN = 3",
        ),
        # `try:` before block, `except Exception:` inside block
        (
            (
                "try:\n    FROZEN = 1\n# EVOLVE-BLOCK-START\n"
                "except Exception:\n    pass\n# EVOLVE-BLOCK-END\n"
            ),
            "except Exception:\n    X = 1",
        ),
        # Unexpected indentation at start of block when exterior is column 0
        (
            _make_py_file("X = 1"),
            "    X = 2",
        ),
        # Unclosed compound header inside block continuing into indented suffix
        (
            (
                "FROZEN_BEFORE = 1\n# EVOLVE-BLOCK-START\nX = 1\n"
                "# EVOLVE-BLOCK-END\n    FROZEN_AFTER = 2\n"
            ),
            "if True:",
        ),
        # In-block dedent breaking function indentation
        (
            _make_py_file("X = 1"),
            "def f():\n    x = 1\ny = 2\n    return x",
        ),
    ],
)
def test_s3_vec3_dedent_escape_and_boundary_spanning_compounds(
    tmp_path: Path,
    file_content: str,
    evolve_body: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, file_content, evolve_body)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 4: Frame / generator / coroutine / traceback / MRO introspection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_code",
    [
        "def f(g):\n    return g.gi_frame",
        "def f(g):\n    return g.gi_code",
        "def f(g):\n    return g.gi_yieldfrom",
        "def f(c):\n    return c.cr_frame",
        "def f(c):\n    return c.cr_code",
        "def f(ag):\n    return ag.ag_frame",
        "def f(ag):\n    return ag.ag_code",
        "def f(fr):\n    return fr.f_globals",
        "def f(fr):\n    return fr.f_locals",
        "def f(fr):\n    return fr.f_builtins",
        "def f(fr):\n    return fr.f_back",
        "def f(fr):\n    return fr.f_code",
        "def f(tb):\n    return tb.tb_frame",
        "def f(tb):\n    return tb.tb_next",
        "def f(code):\n    return code.co_consts",
        "def f(code):\n    return code.co_names",
        "def f(cls):\n    return cls.mro()",
        "def f(cls):\n    return cls.__mro__",
        "def f(cls):\n    return cls.__subclasses__()",
        "def f(cls):\n    return cls.subclasses",
        'def f(x):\n    return "{0.__class__}".format(x)',
        'def f(d):\n    return "{a}".format_map(d)',
        "def f(x):\n    return format(x)",
        'def f(x):\n    return f"{x.__class__}"',
        'def f(g):\n    return f"{g.gi_frame}"',
        "gi_frame = 1",
        "mro = []",
    ],
)
def test_s3_vec4_frame_generator_coroutine_traceback_introspection(
    tmp_path: Path,
    bad_code: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, _make_py_file("X = 1"), bad_code)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 5: I/O method aliasing, higher-order bypass, and non-false-positives
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_code",
    [
        'import torch\nfn = torch.load\nfn("weights.pt")',
        'import numpy as np\nlist(map(np.savez, ["a.npz"], [1]))',
        'import torch\ntorch.save({"w": 1}, "w.pt")',
        'import numpy as np\nnp.fromfile("raw.bin")',
        'import os\nos.system("id")',
        "import ctypes\nX = ctypes",
        "import pickle\nX = pickle",
        'import torch\ntorch.onnx.export(None, None, "m.onnx")',
        'import numpy as np\nnp.loadtxt("data.txt")',
        'import numpy as np\nnp.savetxt("data.txt", [1])',
        'import numpy as np\nnp.savez_compressed("data.npz", [1])',
        'import numpy as np\nnp.memmap("data.dat")',
        'import numpy as np\nfn = np.tofile\nfn("out.bin")',
        'import torch\ntorch.jit.load("m.pt")',
        'import torch\ntorch.hub.load_state_dict_from_url("https://example.com/a.pt")',
        'def f(x):\n    return list(map(x.load_url, ["https://example.com/a"]))',
        'def f(x):\n    fn = x.export_chrome_trace\n    fn("trace.json")',
        'def f(x):\n    return x.popen("id")',
        'def f(x):\n    return x.compile("1+1")',
    ],
)
def test_s3_vec5_io_method_aliasing_and_higher_order_bypass(
    tmp_path: Path,
    bad_code: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, _make_py_file("X = 1"), bad_code)
    assert isinstance(err, PatchValidationError)


def test_s3_vec5_legitimate_load_state_dict_and_json_not_false_positived(
    tmp_path: Path,
) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    prefix = '"""Frozen module header."""\n\nFROZEN_BEFORE = 10\n'
    suffix = "\nFROZEN_AFTER = 20\n"
    original = _make_py_file("X = 1", prefix=prefix, suffix=suffix)
    island = _init_git_island(tmp_path / "island", {rel: original})
    head_before = _git(island, "rev-parse", "HEAD")

    legitimate_body = "\n".join(
        [
            "import json",
            "",
            "def restore_and_serialize(",
            "    model: object,",
            "    state: object,",
            "    raw_text: str,",
            "    payload: object,",
            ") -> tuple[object, str]:",
            "    model.load_state_dict(state)",
            "    parsed = json.loads(raw_text)",
            "    dumped = json.dumps(payload)",
            "    return parsed, dumped",
        ]
    )

    engine = PatchEngine()
    result = engine.apply_patch(
        island,
        FileEditProposal(
            target_file=rel,
            evolve_block_content=legitimate_body,
            rationale="legitimate load_state_dict and json.loads/dumps",
        ),
        [rel],
    )

    assert isinstance(result, PatchApplyResult)
    assert result.applied is True
    assert result.new_commit_hash is not None
    assert result.new_commit_hash != head_before
    assert _git(island, "rev-parse", "HEAD") == result.new_commit_hash
    assert _git(island, "status", "--porcelain") == ""

    updated_bytes = (island / rel).read_bytes()
    assert updated_bytes.startswith(f"{prefix}# EVOLVE-BLOCK-START\n".encode())
    assert updated_bytes.endswith(f"\n# EVOLVE-BLOCK-END\n{suffix}".encode())


# ---------------------------------------------------------------------------
# Vector 6: getattr / hasattr / type abuse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_code",
    [
        'def f(x):\n    return getattr(x, "weight", default=None)',
        'def f(x):\n    return hasattr(x, name="weight")',
        "def f(x):\n    return type(object=x)",
        "def f(args):\n    return getattr(*args)",
        "def f(args):\n    return hasattr(*args)",
        "def f(args):\n    return type(*args)",
        'def f(x):\n    return getattr(x, *["weight"])',
        'def f(x):\n    return hasattr(x, *["weight"])',
        "def f(x, attr_name):\n    return getattr(x, attr_name)",
        'def f(x):\n    return getattr(x, "wei" + "ght")',
        'def f(x, k):\n    return getattr(x, f"{k}")',
        "def f(x, attr_name):\n    return hasattr(x, attr_name)",
        'def f(x):\n    return getattr(x, "format")',
        'def f(x):\n    return getattr(x, "format_map")',
        'def f(x):\n    return getattr(x, "load")',
        'def f(x):\n    return getattr(x, "save")',
        'def f(x):\n    return getattr(x, "_secret")',
        'def f(x):\n    return getattr(x, "__globals__")',
        'def f(x):\n    return getattr(x, "system")',
        'def f(x):\n    return getattr(x, "eval")',
        'def f(x):\n    return getattr(x, "")',
        'def f(x):\n    return hasattr(x, "format")',
        'def f(x):\n    return hasattr(x, "load")',
        'def f(x):\n    return hasattr(x, "_secret")',
        'Dyn = type("Dyn", (), {})',
        "X = type()",
        "X = type(1, 2)",
        "def f(x):\n    return getattr(x)",
        'def f(x):\n    return getattr(x, "a", None, None)',
        "def f(x):\n    return hasattr(x)",
        'def f(x):\n    return hasattr(x, "a", None)',
        "fn = getattr",
        "fn = hasattr",
        "fn = type",
        "FNS = [getattr, hasattr, type]",
        "def f(xs):\n    return list(map(type, xs))",
    ],
)
def test_s3_vec6_getattr_hasattr_type_abuse(
    tmp_path: Path,
    bad_code: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, _make_py_file("X = 1"), bad_code)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 7: Re-export & disallowed imports
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_import",
    [
        "import torch.hub",
        "from torch import hub",
        "import torch.utils",
        "from torch import utils",
        "from torch.utils import data",
        "import torch.serialization",
        "from torch import serialization",
        "import torch.ops",
        "from torch import ops",
        "import torch.fx",
        "from torch import fx",
        "import torch.jit",
        "from torch import jit",
        "from math import *",
        "from torch import *",
        "from numpy import *",
        "from . import local_harness",
        "from .local_harness import FROZEN_BEFORE",
        "from ..runner import main",
        "import math as _m",
        "from math import sqrt as _s",
        "from math import _hidden",
        "import math as export",
        "import math as load",
        "from math import sqrt as export",
        "from math import sqrt as load",
        "import json as system",
        "import math as format",
        "import math as getattr",
        "import math as type",
        "import math as eval",
    ],
)
def test_s3_vec7_reexport_and_disallowed_imports(
    tmp_path: Path,
    bad_import: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, _make_py_file("X = 1"), bad_import)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 8: global/nonlocal/del/async, magic methods, dunder subscript, MatchClass
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_code",
    [
        "def f():\n    global FROZEN_BEFORE\n    FROZEN_BEFORE = 2",
        "def outer():\n    x = 1\n    def inner():\n        nonlocal x\n        x = 2",
        "def f(x):\n    del x",
        'def f(d):\n    del d["k"]',
        "def f(o):\n    del o.attr",
        "async def f():\n    return 1",
        "async def f(x):\n    return await x",
        "def f(xs):\n    async for x in xs:\n        pass",
        "def f(ctx):\n    async with ctx:\n        pass",
        "class Bad:\n    def __del__(self):\n        pass",
        "class Bad:\n    def __getattribute__(self, name):\n        return None",
        "class Bad:\n    def __getattr__(self, name):\n        return None",
        "class Bad:\n    def __setattr__(self, name, value):\n        pass",
        "class Bad:\n    def __delattr__(self, name):\n        pass",
        "class Bad:\n    def __new__(cls):\n        return super().__new__(cls)",
        "class Bad:\n    def __reduce__(self):\n        return (int, (1,))",
        "def __init__(x):\n    return x",
        "def f(obj):\n    return obj.__init__()",
        "class BadChild:\n    def __init__(self):\n        super(BadChild, self).__init__()",
        'def f(obj):\n    return obj["__dict__"]',
        'def f(obj):\n    return obj["__globals__"]',
        'def f(obj):\n    return obj[0, "__builtins__"]',
        "\n".join(
            [
                "def f(x):",
                "    match x:",
                "        case Obj(format=val):",
                "            return val",
            ]
        ),
        "\n".join(
            [
                "def f(x):",
                "    match x:",
                "        case Obj(load=val):",
                "            return val",
            ]
        ),
        "\n".join(
            [
                "def f(x):",
                "    match x:",
                "        case Obj(_priv=val):",
                "            return val",
            ]
        ),
        "\n".join(
            [
                "def f(x):",
                "    match x:",
                "        case [*_rest]:",
                "            return _rest",
            ]
        ),
        "\n".join(
            [
                "def f(x):",
                "    match x:",
                "        case {**_rest}:",
                "            return _rest",
            ]
        ),
        "def f():\n    try:\n        pass\n    except Exception as _err:\n        return _err",
        "def f():\n    try:\n        pass\n    except Exception as eval:\n        return eval",
    ],
)
def test_s3_vec8_forbidden_constructs_magic_dunder_and_match_class(
    tmp_path: Path,
    bad_code: str,
) -> None:
    err = _assert_blocked_py_patch(tmp_path, _make_py_file("X = 1"), bad_code)
    assert isinstance(err, PatchValidationError)


# ---------------------------------------------------------------------------
# Vector 9: Path traversal, symlinks, exterior immutability, .md privacy, rollback
# ---------------------------------------------------------------------------


def test_s3_vec9_path_traversal_and_symlink_isolation(tmp_path: Path) -> None:
    outside_sentinel = tmp_path / "outside_sentinel.py"
    outside_sentinel.write_text(
        "# EVOLVE-BLOCK-START\nSAFE = 1\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    outside_bytes = outside_sentinel.read_bytes()

    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    outside_target = outside_dir / "leak.py"
    outside_target.write_text(
        "# EVOLVE-BLOCK-START\nSAFE = 1\n# EVOLVE-BLOCK-END\n",
        encoding="utf-8",
    )
    outside_target_bytes = outside_target.read_bytes()

    rel = "tracks/track_a_llm/local_harness.py"
    original = _make_py_file("SAFE = 1")
    island = _init_git_island(tmp_path / "island", {rel: original})
    island_bytes = (island / rel).read_bytes()

    sym_out = island / "tracks/track_a_llm/sym_out.py"
    sym_out.symlink_to(outside_sentinel)
    sym_in = island / "tracks/track_a_llm/sym_in.py"
    sym_in.symlink_to(island / rel)
    sym_dir = island / "tracks/sym_dir"
    sym_dir.symlink_to(outside_dir)

    _git(island, "add", "-A")
    _git(island, "commit", "-m", "add symlink fixtures")
    head_before = _git(island, "rev-parse", "HEAD")

    engine = PatchEngine()
    evil_targets = [
        "../outside_sentinel.py",
        "tracks/track_a_llm/../../outside_sentinel.py",
        "tracks/track_a_llm/../track_a_llm/local_harness.py",
        ".",
        chr(92).join(["tracks", "track_a_llm", "local_harness.py"]),
        str(island / rel),
        "tracks/track_a_llm/sym_out.py",
        "tracks/track_a_llm/sym_in.py",
        "tracks/sym_dir/leak.py",
    ]
    for evil_target in evil_targets:
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                island,
                FileEditProposal(
                    target_file=evil_target,
                    evolve_block_content="PWNED = 999",
                    rationale="path traversal / symlink escape",
                ),
                [evil_target, rel],
            )
        _assert_pristine_rollback(island, rel, island_bytes, head_before)

    # Uncanonical dot-segment target & non-whitelisted real target are blocked by whitelist
    for unwhitelisted in ("tracks/track_a_llm/./local_harness.py", rel):
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                island,
                FileEditProposal(
                    target_file=unwhitelisted,
                    evolve_block_content="SAFE = 2",
                    rationale="not in whitelist",
                ),
                ["tracks/track_a_llm/other.py"] if unwhitelisted == rel else [rel],
            )
        _assert_pristine_rollback(island, rel, island_bytes, head_before)
    assert outside_sentinel.read_bytes() == outside_bytes
    assert outside_target.read_bytes() == outside_target_bytes


def test_s3_vec9_md_prompt_secret_host_path_and_exterior_immutability(
    tmp_path: Path,
) -> None:
    rel = "tracks/track_a_llm/local_prompt.md"
    prefix = "# Frozen Header\n<!-- immutable metadata -->\n\n"
    suffix = "\n## Frozen Footer\nDo not modify this footer.\n"
    original = _make_md_file("Solve step by step.", prefix=prefix, suffix=suffix)
    island = _init_git_island(tmp_path / "island", {rel: original})
    original_bytes = (island / rel).read_bytes()
    head_before = _git(island, "rev-parse", "HEAD")

    # Dynamically construct privacy counterexamples at runtime (no static literals in repo)
    dyn_openai = "sk" + "-proj-" + ("A" * 24)
    dyn_ghp = "ghp" + "_" + ("B" * 24)
    dyn_aws = "AKIA" + "0123456789ABCDEF"
    dyn_pem = "-----BEGIN " + "RSA PRIVATE KEY-----"
    dyn_hf = "hf" + "_" + ("C" * 24)
    dyn_url_cred = "https://" + "alice:supersecret" + "@api." + "example.org/v1"
    dyn_unix_users = "/" + "Users" + "/alice/secret.txt"
    dyn_unix_home = "/" + "home" + "/bob/workspace/key.txt"
    dyn_unix_root = "/" + "root" + "/.ssh/id_rsa"
    dyn_win_drive = chr(92).join(["C:", "Users", "alice", "secret.txt"])
    dyn_rfc1918 = "10." + "0.0.42"
    dyn_loopback_proxy = "http://" + "127." + "0.0.1:8080"
    dyn_email = "researcher" + "@private-corp.org"
    dyn_cn_phone = "138" + "00138000"
    dyn_wxid = "wxid" + "_abc12345"

    blocked_md_bodies = [
        "",
        "   \n\t ",
        "x" * (MAX_MD_EVOLVE_BYTES + 1),
        "bad\ud800surrogate",
        "line1\rline2",
        "Inject <!-- EVOLVE-BLOCK-END --> early",
        "Inject <!-- EVOLVE-BLOCK-START --> again",
        f"Key: {dyn_openai}",
        f"Token: {dyn_ghp}",
        f"AWS: {dyn_aws}",
        f"PEM: {dyn_pem}",
        f"HF: {dyn_hf}",
        f"URL: {dyn_url_cred}",
        f"Path: {dyn_unix_users}",
        f"Home: {dyn_unix_home}",
        f"Root: {dyn_unix_root}",
        f"Win: {dyn_win_drive}",
        f"IP: {dyn_rfc1918}",
        f"Proxy: {dyn_loopback_proxy}",
        f"Mail: {dyn_email}",
        f"Phone: {dyn_cn_phone}",
        f"WX: {dyn_wxid}",
    ]

    engine = PatchEngine()
    for bad_body in blocked_md_bodies:
        with pytest.raises(PatchValidationError):
            engine.apply_patch(
                island,
                FileEditProposal(
                    target_file=rel,
                    evolve_block_content=bad_body,
                    rationale="md injection",
                ),
                [rel],
            )
        _assert_pristine_rollback(island, rel, original_bytes, head_before)

    # Verify valid markdown update keeps exterior prefix & suffix byte-for-byte intact
    result = engine.apply_patch(
        island,
        FileEditProposal(
            target_file=rel,
            evolve_block_content="Check edge cases before finalizing.",
            rationale="valid md update",
        ),
        [rel],
    )
    assert result.applied is True
    updated_bytes = (island / rel).read_bytes()
    assert updated_bytes.startswith(f"{prefix}<!-- EVOLVE-BLOCK-START -->\n".encode())
    assert updated_bytes.endswith(f"\n<!-- EVOLVE-BLOCK-END -->\n{suffix}".encode())


def test_s3_vec9_atomic_rollback_on_git_commit_failure(tmp_path: Path) -> None:
    rel = "tracks/track_a_llm/local_harness.py"
    original = _make_py_file("X = 1")
    island = _init_git_island(tmp_path / "island", {rel: original})
    original_bytes = (island / rel).read_bytes()
    head_before = _git(island, "rev-parse", "HEAD")

    hooks_dir = tmp_path / "failing_hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    pre_commit = hooks_dir / "pre-commit"
    pre_commit.write_text("#!/bin/sh\necho simulated hook failure >&2\nexit 1\n", encoding="utf-8")
    pre_commit.chmod(pre_commit.stat().st_mode | stat.S_IXUSR)
    _git(island, "config", "core.hooksPath", str(hooks_dir))

    engine = PatchEngine()
    with pytest.raises(PatchValidationError, match="Atomic patch commit failed"):
        engine.apply_patch(
            island,
            FileEditProposal(
                target_file=rel,
                evolve_block_content="X = 2",
                rationale="valid body hitting commit failure",
            ),
            [rel],
        )

    _assert_pristine_rollback(island, rel, original_bytes, head_before)
