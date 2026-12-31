from app.services.traceback_parser import parse_traceback


def test_syntax_and_indentation_errors_not_mapped_to_conditionals() -> None:
    syn = parse_traceback('  File "app.py", line 6\nSyntaxError: expected \':\'')
    assert syn.exception_type == "SyntaxError"
    assert syn.line_number == 6
    assert syn.suggested_concept is None

    ind = parse_traceback(
        '  File "app.py", line 4\nIndentationError: unexpected indent'
    )
    assert ind.exception_type == "IndentationError"
    assert ind.line_number == 4
    assert ind.suggested_concept is None


def test_prefers_user_frame_over_stdlib_frames() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "C:\\Users\\learner\\my_script.py", line 14, in main\n'
        "    data = json.loads(raw)\n"
        '  File "C:\\Python313\\Lib\\json\\__init__.py", line 346, in loads\n'
        '  File "/usr/lib/python3.11/json/decoder.py", line 355, in raw_decode\n'
        "json.decoder.JSONDecodeError: Expecting value"
    )
    parsed = parse_traceback(tb)
    assert parsed.exception_type == "json.decoder.JSONDecodeError"
    assert parsed.line_number == 14


def test_prefers_user_frame_over_site_packages_and_dist_packages() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "/home/dev/project/solve.py", line 9, in <module>\n'
        '  File "/home/dev/project/.venv/lib/python3.12/site-packages/httpx/_client.py", line 100\n'
        '  File "/usr/local/lib/python3.12/dist-packages/anyio/_core.py", line 42\n'
        "ValueError: invalid URL"
    )
    parsed = parse_traceback(tb)
    assert parsed.exception_type == "ValueError"
    assert parsed.line_number == 9
    assert parsed.suggested_concept == "variables_and_types"


def test_prefers_user_frame_over_framework_and_exply_internal_frames() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "C:\\projects\\practice\\fastapi_demo.py", line 22, in handler\n'
        '  File "C:\\projects\\Exply\\backend\\app\\services\\teaching.py", line 55\n'
        '  File "C:\\projects\\Exply\\backend\\.venv\\Lib\\site-packages'
        '\\starlette\\routing.py", line 70\n'
        '  File "<frozen importlib._bootstrap>", line 1360\n'
        "KeyError: 'name'"
    )
    parsed = parse_traceback(tb)
    assert parsed.exception_type == "KeyError"
    assert parsed.line_number == 22
    assert parsed.suggested_concept == "dicts_and_sets"


def test_fallback_to_last_frame_when_only_library_frames_exist() -> None:
    tb = (
        "Traceback (most recent call last):\n"
        '  File "/usr/lib/python3.11/runpy.py", line 198, in _run_module_as_main\n'
        '  File "/usr/lib/python3.11/site-packages/pkg/mod.py", line 88, in run\n'
        "RuntimeError: boom"
    )
    parsed = parse_traceback(tb)
    assert parsed.exception_type == "RuntimeError"
    assert parsed.line_number == 88
    assert parsed.suggested_concept is None


def test_preserves_existing_runtime_exception_classifications() -> None:
    assert parse_traceback("ZeroDivisionError: division by zero").suggested_concept == (
        "operators_and_expressions"
    )
    assert parse_traceback("IndexError: list index out of range").suggested_concept == "lists"
    assert parse_traceback("NameError: name 'x' is not defined").suggested_concept == "scope"
    assert parse_traceback("RecursionError: maximum recursion depth").suggested_concept == (
        "recursion"
    )
    assert parse_traceback("AttributeError: no attr").suggested_concept == "basic_classes"
    assert parse_traceback("TypeError: bad operand").suggested_concept == "variables_and_types"
    assert parse_traceback("UnboundLocalError: local var").suggested_concept == "scope"


def test_handles_missing_or_incomplete_traceback_metadata() -> None:
    empty = parse_traceback("")
    assert empty.exception_type is None
    assert empty.line_number is None
    assert empty.suggested_concept is None

    generic_line = parse_traceback("Unexpected token near line 7")
    assert generic_line.exception_type is None
    assert generic_line.line_number == 7
    assert generic_line.suggested_concept is None
