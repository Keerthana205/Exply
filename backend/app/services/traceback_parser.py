import re
from dataclasses import dataclass

_FILE_FRAME_RE = re.compile(r'File\s+"([^"]*)",\s*line\s+(\d+)')
_EXC_LINE_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning|Exit))(?::\s*(.*))?$"
)
_SYNTAX_LINE_RE = re.compile(r"\bline\s+(\d+)\b", re.IGNORECASE)

_NON_USER_PATH_RE = re.compile(
    r"(?:"
    r"^<frozen\b"
    r"|/(?:site-packages|dist-packages)/"
    r"|/lib/python\d+(?:\.\d+)?/"
    r"|/python\d+(?:\.\d+)?/lib/"
    r"|/\.?venv/"
    r"|/exply/backend/app/"
    r")",
    re.IGNORECASE,
)

_EXCEPTION_CONCEPT_MAP: dict[str, str] = {
    "RecursionError": "recursion",
    "ZeroDivisionError": "operators_and_expressions",
    "OverflowError": "operators_and_expressions",
    "TypeError": "variables_and_types",
    "ValueError": "variables_and_types",
    "NameError": "scope",
    "UnboundLocalError": "scope",
    "IndexError": "lists",
    "KeyError": "dicts_and_sets",
    "AttributeError": "basic_classes",
    "StopIteration": "loops",
}


@dataclass(frozen=True)
class ParsedTraceback:
    exception_type: str | None
    exception_message: str | None
    line_number: int | None
    suggested_concept: str | None


def truncate_error_text(error_text: str, max_chars: int = 6000) -> str:
    """Keep the end of the traceback when error_text exceeds the limit."""
    if len(error_text) <= max_chars:
        return error_text
    return error_text[-max_chars:]


def _is_non_user_frame(file_path: str) -> bool:
    normalized = file_path.strip().replace("\\", "/")
    if not normalized:
        return True
    return _NON_USER_PATH_RE.search(normalized) is not None


def _select_line_number(error_text: str) -> int | None:
    frames = _FILE_FRAME_RE.findall(error_text)
    if frames:
        user_frames = [
            int(line_no) for path, line_no in frames if not _is_non_user_frame(path)
        ]
        if user_frames:
            return user_frames[-1]
        return int(frames[-1][1])

    fallback = _SYNTAX_LINE_RE.findall(error_text)
    if fallback:
        return int(fallback[-1])
    return None


def parse_traceback(error_text: str) -> ParsedTraceback:
    """Extract exception type, message, user-code line number, and likely concept."""
    lines = [line.strip() for line in error_text.splitlines() if line.strip()]
    exception_type: str | None = None
    exception_message: str | None = None

    for line in reversed(lines):
        match = _EXC_LINE_RE.match(line)
        if match:
            exception_type = match.group(1)
            exception_message = (match.group(2) or "").strip() or None
            break

    line_number = _select_line_number(error_text)

    short_exc = exception_type.split(".")[-1] if exception_type else None
    suggested_concept = _EXCEPTION_CONCEPT_MAP.get(short_exc) if short_exc else None

    return ParsedTraceback(
        exception_type=exception_type,
        exception_message=exception_message,
        line_number=line_number,
        suggested_concept=suggested_concept,
    )
