"""
Regression test for the app.compiler <-> app.etl.helpers circular import
fix (code-quality scan, item 6/12).

app.compiler.yacc needs is_coordinate_like_column/_arith_expr_display_name,
which used to live in app.etl.helpers - but app.etl.helpers itself does
`from app.compiler.ast_nodes import *`, and importing any submodule of
app.compiler always runs app/compiler/__init__.py, which eagerly does
`from app.compiler.yacc import *`. That made the two subpackages mutually
dependent at the module level. It only "worked" before this fix because
app/__init__.py happens to do `from app.compiler import *` before
`from app.etl import *`, forcing app.compiler (and, as a side effect,
app.etl.helpers, since yacc.py pulls it in) to finish initializing before
anything could trigger the reverse order - an implicit, undocumented
ordering dependency that would break the moment it was ever changed.

Within a single pytest process, Python caches every import in
sys.modules, so re-importing a module in a different order than some
earlier test already established proves nothing - the second import just
returns the cached module instantly, successful or not. Each check here
therefore runs in its own fresh subprocess (empty sys.modules), actually
exercising a specific import order, matching how the bug was diagnosed
and fixed in the first place.
"""
import subprocess
import sys

import pytest


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    "code",
    [
        pytest.param("import app.compiler.yacc", id="yacc-first"),
        pytest.param("import app.etl.helpers", id="helpers-first"),
        pytest.param("import app.core.query_utils", id="query_utils-first"),
        pytest.param(
            "import app.etl.helpers; import app.compiler.yacc",
            id="helpers-then-yacc",
        ),
        pytest.param(
            "import app.compiler.yacc; import app.etl.helpers",
            id="yacc-then-helpers",
        ),
        pytest.param("import app", id="whole-app-package"),
    ],
)
def test_module_imports_cleanly_in_a_fresh_process(code):
    result = _run(code)
    assert result.returncode == 0, (
        f"import failed in a fresh process (code: {code!r}):\n{result.stderr}"
    )


def test_yacc_and_helpers_resolve_to_the_same_shared_implementation():
    # Both app.compiler.yacc and app.etl.helpers must end up using the
    # exact same is_coordinate_like_column/_arith_expr_display_name from
    # app.core.query_utils, not two independent copies that could drift
    # apart again. Imported with "from ... import name" throughout,
    # matching how the real code imports these (see the module docstring
    # above and test_app_core_dotted_attribute_access_is_a_separate_pre_
    # existing_issue below for why "import app.core.query_utils as q"
    # specifically is not a safe way to reach this module here).
    result = _run(
        "from app.compiler.yacc import is_coordinate_like_column as y_col, "
        "_arith_expr_display_name as y_name; "
        "from app.etl.helpers import is_coordinate_like_column as h_col, "
        "_arith_expr_display_name as h_name; "
        "from app.core.query_utils import is_coordinate_like_column as q_col, "
        "_arith_expr_display_name as q_name; "
        "assert y_col is q_col; "
        "assert h_col is q_col; "
        "assert y_name is q_name; "
        "assert h_name is q_name; "
        "print('OK')"
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_query_utils_source_has_no_compiler_or_etl_import():
    # app.core.query_utils is the whole point of the fix: a leaf module
    # neither app.compiler nor app.etl needs the other to reach. Checked
    # at the source level (not by inspecting sys.modules after importing
    # it) because app/__init__.py unconditionally imports both
    # app.compiler and app.etl itself the moment anything under the app
    # namespace is touched - including app.core.query_utils - so the
    # *process's* sys.modules always ends up with both regardless of
    # which submodule you actually asked for. That's a separate,
    # pre-existing property of app/__init__.py, not something this
    # module's own imports cause.
    import pathlib

    source = pathlib.Path("app/core/query_utils.py").read_text()
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("import app.") or stripped.startswith("from app."):
            pytest.fail(f"app/core/query_utils.py has an app.* import: {stripped!r}")


def test_app_core_dotted_attribute_access_is_a_separate_pre_existing_issue():
    # app/__init__.py does `from app.compiler import *` then
    # `from app.etl import *`. Because app/etl/__init__.py does
    # `from app.etl.core import *`, and Python automatically sets
    # app.etl.core as an attribute of the app.etl package the moment that
    # submodule is imported, the second wildcard import re-exports that
    # automatic "core" attribute into the top-level app package too -
    # silently overwriting app's own "core" attribute (correctly the
    # app.core package after the first wildcard import) with the
    # app.etl.core module instead. This pre-dates this fix - the exact
    # same failure happens for app.core.errors/app.core.result_monad,
    # which this fix never touched - and only affects dotted attribute
    # access of the form "import app.core.X as y" (or "import app" then
    # "app.core.X") once the app package has been fully imported; a
    # direct "from app.core.X import name" (what every real caller in
    # this codebase actually uses) is unaffected. Documented here as a
    # known, separate pre-existing issue so a future fix doesn't have to
    # rediscover it; not in scope for item 6.
    result = _run(
        "import app; import app.core.errors as e; print('OK')"
    )
    assert result.returncode != 0
    assert "cannot import name 'errors' from 'app.etl.core'" in result.stderr
