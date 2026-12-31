import ast
import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.ai.schemas import (
    ALLOWED_CONCEPT_SET,
    DebugOutput,
    ExplainOutput,
    GeneratedExerciseOutput,
    GradeOutput,
    HintOutput,
    MentorOutput,
)

T = TypeVar("T", bound=BaseModel)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL | re.IGNORECASE)
_CODE_BLOCK_RE = re.compile(r"```(?:[a-zA-Z0-9_+-]*)?\n?(.*?)```", re.DOTALL)


def _extract_json_str(raw: str) -> str:
    text = raw.strip()
    match = _FENCE_RE.match(text)
    if match:
        return match.group(1).strip()
    return text


def parse_and_validate_explain(
    raw: str,
    start_line: int,
    end_line: int,
) -> ExplainOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = ExplainOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    # Verify every cited line number lies inside [start_line, end_line].
    valid_notes = []
    for note in output.notes:
        if (
            note.start_line < start_line
            or note.end_line > end_line
            or note.end_line < note.start_line
        ):
            raise ValueError(
                f"Line note {note.start_line}-{note.end_line} outside selection "
                f"{start_line}-{end_line}."
            )
        valid_notes.append(note)

    # Drop unknown concept codes cleanly.
    filtered_concepts = [c for c in output.concept_codes if c in ALLOWED_CONCEPT_SET]

    return output.model_copy(
        update={
            "notes": valid_notes,
            "concept_codes": list(dict.fromkeys(filtered_concepts)),
        }
    )


def parse_and_validate_mentor(raw: str) -> MentorOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = MentorOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    filtered_concepts = [c for c in output.concept_codes if c in ALLOWED_CONCEPT_SET]
    return output.model_copy(
        update={
            "concept_codes": list(dict.fromkeys(filtered_concepts)),
        }
    )


def parse_and_validate_debug(
    raw: str,
    suggested_concept: str | None = None,
) -> DebugOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = DebugOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    filtered_concepts = [c for c in output.concept_codes if c in ALLOWED_CONCEPT_SET]
    if suggested_concept and suggested_concept in ALLOWED_CONCEPT_SET:
        if suggested_concept not in filtered_concepts:
            filtered_concepts.insert(0, suggested_concept)

    return output.model_copy(
        update={"concept_codes": list(dict.fromkeys(filtered_concepts))}
    )


def count_code_lines(text: str) -> int:
    total = 0
    for block in _CODE_BLOCK_RE.findall(text):
        total += len([line for line in block.splitlines() if line.strip()])
    return total


def parse_and_validate_hint(raw: str, expected_level: int) -> HintOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = HintOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    if output.level != expected_level:
        raise ValueError(f"Expected hint level {expected_level}, got {output.level}.")

    if expected_level <= 3 and count_code_lines(output.content) > 6:
        raise ValueError("Hint levels 1 to 3 must not contain more than 6 lines of code.")

    return output


def _can_ast_parse(code: str) -> bool:
    text = code.strip()
    if not text:
        return False
    for mode in ("eval", "exec"):
        try:
            ast.parse(text, mode=mode)
            return True
        except SyntaxError:
            continue
    return False


def parse_and_validate_exercise(raw: str) -> GeneratedExerciseOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = GeneratedExerciseOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    if output.concept_code not in ALLOWED_CONCEPT_SET:
        raise ValueError(f"Unknown concept_code: {output.concept_code}")

    prompt = output.prompt
    key = output.answer_key
    if not isinstance(prompt.get("question"), str) or not str(prompt["question"]).strip():
        raise ValueError("Exercise prompt must include a non-empty question.")

    if output.type == "predict_output":
        code = prompt.get("code")
        expected = key.get("expected_output")
        if not isinstance(code, str) or not _can_ast_parse(code):
            raise ValueError("predict_output code must be valid Python syntax.")
        if not isinstance(expected, str) or not expected.strip():
            raise ValueError("predict_output must include a non-empty expected_output.")

    elif output.type in ("mcq", "find_bug"):
        options = prompt.get("options")
        correct = key.get("correct_option")
        if not isinstance(options, list) or len(options) < 2:
            raise ValueError(f"{output.type} must include at least 2 options.")
        option_keys = {
            str(opt.get("key", "")).strip().lower()
            for opt in options
            if isinstance(opt, dict) and str(opt.get("key", "")).strip()
        }
        if not isinstance(correct, str) or correct.strip().lower() not in option_keys:
            raise ValueError(f"{output.type} correct_option must match one of the option keys.")

    elif output.type == "fill_blank":
        accepted = key.get("accepted_ast")
        if not isinstance(accepted, list) or not accepted:
            raise ValueError("fill_blank must include a non-empty accepted_ast list.")
        if not all(isinstance(item, str) and _can_ast_parse(item) for item in accepted):
            raise ValueError("fill_blank accepted_ast items must be valid Python syntax.")
        if not isinstance(prompt.get("template"), str) or not str(prompt["template"]).strip():
            raise ValueError("fill_blank must include a non-empty template.")

    elif output.type == "explain_code":
        code = prompt.get("code")
        checklist = key.get("checklist")
        if not isinstance(code, str) or not _can_ast_parse(code):
            raise ValueError("explain_code code must be valid Python syntax.")
        if not isinstance(checklist, list) or not checklist:
            raise ValueError("explain_code must include a non-empty checklist.")

    elif output.type == "coding_problem":
        test_script = prompt.get("test_script")
        expected = key.get("expected_output")
        if not isinstance(test_script, str) or not _can_ast_parse(test_script):
            raise ValueError("coding_problem test_script must be valid Python syntax.")
        if not isinstance(expected, str) or not expected.strip():
            raise ValueError("coding_problem must include a non-empty expected_output.")

    return output


def parse_and_validate_grade(raw: str, expected_items: list[str]) -> GradeOutput:
    cleaned = _extract_json_str(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc

    try:
        output = GradeOutput.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"Schema validation failed: {exc}") from exc

    if len(output.checklist) != len(expected_items):
        raise ValueError(
            f"Checklist length mismatch: expected {len(expected_items)}, "
            f"got {len(output.checklist)}."
        )

    return output
