import ast
import logging
from dataclasses import dataclass
from typing import Any

from app.ai.gemini_client import AIClient
from app.ai.redact import redact_secrets
from app.ai.validator import parse_and_validate_grade
from app.errors import AppError

logger = logging.getLogger("exply")


@dataclass(frozen=True)
class EvaluationResult:
    correct: bool
    score: float
    evaluator: str
    evidence_weight: float
    feedback: dict[str, Any]
    misconception_code: str | None = None


def _normalize_output(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip()


def _parse_ast_dump(code: str) -> str | None:
    stripped = code.strip()
    if not stripped:
        return None
    for mode in ("eval", "exec"):
        try:
            tree = ast.parse(stripped, mode=mode)
            return ast.dump(tree, annotate_fields=True, include_attributes=False)
        except SyntaxError:
            continue
    return None


def evaluate_predict_output(answer: str, answer_key: dict[str, Any]) -> EvaluationResult:
    expected = _normalize_output(str(answer_key.get("expected_output", "")))
    actual = _normalize_output(answer)
    correct = actual == expected
    explanation = str(
        answer_key.get("explanation") or f"Expected output: {expected}"
    )
    misconception = None if correct else answer_key.get("misconception_code")
    return EvaluationResult(
        correct=correct,
        score=1.0 if correct else 0.0,
        evaluator="exact",
        evidence_weight=1.0,
        feedback={
            "message": "Correct." if correct else "Not quite.",
            "explanation": explanation,
            "expected": None if correct else expected,
            "misconception_code": misconception,
        },
        misconception_code=str(misconception) if misconception else None,
    )


def evaluate_choice(
    answer: str,
    answer_key: dict[str, Any],
    evaluator: str,
) -> EvaluationResult:
    expected = str(answer_key.get("correct_option", "")).strip().lower()
    actual = answer.strip().lower()
    correct = actual == expected
    wrong_map = answer_key.get("wrong_misconceptions") or {}
    misconception = None
    if not correct and isinstance(wrong_map, dict):
        misconception = wrong_map.get(actual)
    explanation = str(answer_key.get("explanation") or f"Correct answer: {expected}")
    return EvaluationResult(
        correct=correct,
        score=1.0 if correct else 0.0,
        evaluator=evaluator,
        evidence_weight=1.0,
        feedback={
            "message": "Correct." if correct else "Not quite.",
            "explanation": explanation,
            "expected": None if correct else expected,
            "misconception_code": misconception,
        },
        misconception_code=str(misconception) if misconception else None,
    )


def evaluate_fill_blank(
    answer: str,
    prompt: dict[str, Any],
    answer_key: dict[str, Any],
    ai: AIClient | None = None,
) -> EvaluationResult:
    accepted_list = answer_key.get("accepted_ast") or []
    explanation = str(answer_key.get("explanation") or "")
    actual_dump = _parse_ast_dump(answer)

    if actual_dump is not None and isinstance(accepted_list, list):
        for accepted in accepted_list:
            accepted_dump = _parse_ast_dump(str(accepted))
            if accepted_dump is not None and actual_dump == accepted_dump:
                return EvaluationResult(
                    correct=True,
                    score=1.0,
                    evaluator="ast",
                    evidence_weight=1.0,
                    feedback={
                        "message": "Correct.",
                        "explanation": explanation,
                        "expected": None,
                        "misconception_code": None,
                    },
                )

    # Also allow exact normalized string match as a safe fallback for simple blanks
    # when accepted_ast exists.
    normalized_actual = answer.strip()
    if isinstance(accepted_list, list) and any(
        normalized_actual == str(a).strip() for a in accepted_list
    ):
        return EvaluationResult(
            correct=True,
            score=1.0,
            evaluator="ast",
            evidence_weight=1.0,
            feedback={
                "message": "Correct.",
                "explanation": explanation,
                "expected": None,
                "misconception_code": None,
            },
        )

    # Optional AI rubric fallback only if checklist is provided and AI is available.
    checklist = answer_key.get("checklist")
    if ai is not None and isinstance(checklist, list) and checklist:
        return evaluate_explain_code(answer, prompt, answer_key, ai, weight=0.5)

    expected_preview = str(accepted_list[0]) if accepted_list else None
    return EvaluationResult(
        correct=False,
        score=0.0,
        evaluator="ast",
        evidence_weight=1.0,
        feedback={
            "message": "Not quite.",
            "explanation": (
                explanation
                or "Your answer doesn't quite match what goes in the blank. "
                "Check the Python code carefully and try again."
            ),
            "expected": expected_preview,
            "misconception_code": answer_key.get("misconception_code"),
        },
        misconception_code=(
            str(answer_key["misconception_code"])
            if answer_key.get("misconception_code")
            else None
        ),
    )


def evaluate_coding_problem(answer: str, answer_key: dict[str, Any]) -> EvaluationResult:
    expected = _normalize_output(str(answer_key.get("expected_output", "")))
    actual = _normalize_output(answer)
    correct = actual == expected
    explanation = str(
        answer_key.get("explanation") or f"Expected test output: {expected}"
    )
    return EvaluationResult(
        correct=correct,
        score=1.0 if correct else 0.0,
        evaluator="self_reported",
        evidence_weight=0.6,
        feedback={
            "message": (
                "Correct! Nice work running the test."
                if correct
                else "Your output didn't match yet. Check your code and run the test again."
            ),
            "explanation": explanation,
            "expected": None if correct else expected,
            "misconception_code": None,
            "self_reported": True,
        },
    )


def evaluate_explain_code(
    answer: str,
    prompt: dict[str, Any],
    answer_key: dict[str, Any],
    ai: AIClient | None,
    weight: float = 0.5,
) -> EvaluationResult:
    checklist = [str(item) for item in (answer_key.get("checklist") or [])]
    explanation = str(answer_key.get("explanation") or "")

    if not checklist or ai is None:
        return EvaluationResult(
            correct=False,
            score=0.0,
            evaluator="ai_rubric",
            evidence_weight=weight,
            feedback={
                "message": "Couldn't check your explanation right now. Please try again.",
                "explanation": explanation,
                "checklist": [],
            },
        )

    from pathlib import Path

    prompt_path = Path(__file__).resolve().parents[2] / "prompts" / "grade_v1.txt"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    user_payload = (
        f"Question: {prompt.get('question', '')}\n"
        f"Code:\n{prompt.get('code', '')}\n\n"
        f"Checklist:\n"
        + "\n".join(f"- {item}" for item in checklist)
        + f"\n\nLearner answer:\n{redact_secrets(answer.strip())}\n"
    )

    try:
        full_prompt = f"{system_prompt}\n\n{user_payload}"
        raw = ai.generate_text(prompt=full_prompt, temperature=0.1)
        parsed = parse_and_validate_grade(raw, expected_items=checklist)
    except AppError:
        raise
    except Exception as exc:
        logger.warning("explain_code_grade_failed error=%s", type(exc).__name__)
        return EvaluationResult(
            correct=False,
            score=0.0,
            evaluator="ai_rubric",
            evidence_weight=weight,
            feedback={
                "message": "Couldn't check your explanation right now. Please try again.",
                "explanation": explanation,
                "checklist": [],
            },
        )

    met_count = sum(1 for item in parsed.checklist if item.met)
    total = len(parsed.checklist)
    correct = total > 0 and met_count == total
    score = round(met_count / total, 2) if total > 0 else 0.0
    return EvaluationResult(
        correct=correct,
        score=score,
        evaluator="ai_rubric",
        evidence_weight=weight,
        feedback={
            "message": "Correct." if correct else "Almost there! You covered part of it.",
            "explanation": parsed.feedback or explanation,
            "checklist": [item.model_dump() for item in parsed.checklist],
            "misconception_code": parsed.misconception_code,
        },
        misconception_code=parsed.misconception_code,
    )


def evaluate_attempt(
    exercise_type: str,
    answer: str,
    prompt: dict[str, Any],
    answer_key: dict[str, Any],
    ai: AIClient | None = None,
) -> EvaluationResult:
    if exercise_type == "predict_output":
        return evaluate_predict_output(answer, answer_key)
    if exercise_type == "mcq":
        return evaluate_choice(answer, answer_key, evaluator="mcq")
    if exercise_type == "find_bug":
        return evaluate_choice(answer, answer_key, evaluator="line_match")
    if exercise_type == "fill_blank":
        return evaluate_fill_blank(answer, prompt, answer_key, ai=ai)
    if exercise_type == "coding_problem":
        return evaluate_coding_problem(answer, answer_key)
    if exercise_type == "explain_code":
        return evaluate_explain_code(answer, prompt, answer_key, ai=ai)
    raise ValueError(f"Unsupported exercise type: {exercise_type}")
