"""Verify developer-written seed exercises and misconceptions locally.

This script runs ONLY developer-authored seed snippets in backend/seed/exercises.json.
It never executes learner code.
"""

import ast
import contextlib
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "seed"

EXPECTED_CONCEPTS = {
    "variables_and_types",
    "operators_and_expressions",
    "conditionals",
    "loops",
    "strings",
    "lists",
    "dicts_and_sets",
    "functions",
    "scope",
    "recursion",
    "exceptions",
    "basic_classes",
}
DETERMINISTIC_TYPES = {"predict_output", "mcq", "find_bug", "fill_blank"}


def _can_ast_parse(code: str) -> bool:
    for mode in ("eval", "exec"):
        try:
            ast.parse(code.strip(), mode=mode)
            return True
        except SyntaxError:
            continue
    return False


def main() -> int:
    misconceptions = json.loads((SEED_DIR / "misconceptions.json").read_text(encoding="utf-8"))
    exercises = json.loads((SEED_DIR / "exercises.json").read_text(encoding="utf-8"))

    errors: list[str] = []
    mis_codes = {m["code"] for m in misconceptions}
    for m in misconceptions:
        if m["concept_code"] not in EXPECTED_CONCEPTS:
            errors.append(f"Misconception {m['code']} has unknown concept {m['concept_code']}")

    if len(misconceptions) < 20:
        errors.append(f"Expected at least 20 misconceptions, found {len(misconceptions)}")

    ids = set()
    by_concept: dict[str, list[dict]] = defaultdict(list)
    type_counts: Counter[str] = Counter()

    for ex in exercises:
        eid = ex["id"]
        if eid in ids:
            errors.append(f"Duplicate exercise id: {eid}")
        ids.add(eid)

        concept = ex["concept_code"]
        ex_type = ex["type"]
        prompt = ex["prompt"]
        key = ex["answer_key"]
        by_concept[concept].append(ex)
        type_counts[ex_type] += 1

        if concept not in EXPECTED_CONCEPTS:
            errors.append(f"{eid}: unknown concept {concept}")
        if ex["difficulty"] not in (1, 2, 3):
            errors.append(f"{eid}: invalid difficulty {ex['difficulty']}")

        if ex_type == "predict_output":
            code = prompt["code"]
            expected = key["expected_output"].strip()
            buf = io.StringIO()
            ns: dict = {}
            try:
                with contextlib.redirect_stdout(buf):
                    exec(compile(code, f"<seed:{eid}>", "exec"), ns, ns)
                actual = buf.getvalue().replace("\r\n", "\n").strip()
                if actual != expected:
                    errors.append(
                        f"{eid}: predict_output mismatch expected={expected!r} actual={actual!r}"
                    )
            except Exception as exc:
                errors.append(f"{eid}: predict_output execution failed: {exc}")
            mc = key.get("misconception_code")
            if mc and mc not in mis_codes:
                errors.append(f"{eid}: unknown misconception_code {mc}")

        elif ex_type in ("mcq", "find_bug"):
            options = prompt.get("options", [])
            option_keys = {str(o["key"]) for o in options}
            if str(key.get("correct_option")) not in option_keys:
                errors.append(f"{eid}: correct_option not in options")
            for k, mc in (key.get("wrong_misconceptions") or {}).items():
                if k not in option_keys:
                    errors.append(f"{eid}: wrong_misconceptions key {k} not in options")
                if mc not in mis_codes:
                    errors.append(f"{eid}: unknown misconception_code {mc}")

        elif ex_type == "fill_blank":
            accepted = key.get("accepted_ast", [])
            if not accepted:
                errors.append(f"{eid}: fill_blank missing accepted_ast")
            for item in accepted:
                if not _can_ast_parse(item):
                    errors.append(f"{eid}: fill_blank invalid AST snippet: {item!r}")

        elif ex_type == "explain_code":
            if not _can_ast_parse(prompt.get("code", "")):
                errors.append(f"{eid}: explain_code invalid Python snippet")
            if not key.get("checklist"):
                errors.append(f"{eid}: explain_code missing checklist")

        elif ex_type == "coding_problem":
            if not _can_ast_parse(prompt.get("test_script", "")):
                errors.append(f"{eid}: coding_problem invalid test_script syntax")
            if not key.get("expected_output"):
                errors.append(f"{eid}: coding_problem missing expected_output")
        else:
            errors.append(f"{eid}: unknown type {ex_type}")

    for concept in sorted(EXPECTED_CONCEPTS):
        items = by_concept.get(concept, [])
        if len(items) < 4:
            errors.append(f"Concept {concept} has {len(items)} exercises (need >= 4)")
        det = [i for i in items if i["type"] in DETERMINISTIC_TYPES]
        if len(det) < 2:
            errors.append(f"Concept {concept} has {len(det)} deterministic items (need >= 2)")

    print(f"Misconceptions: {len(misconceptions)}")
    print(f"Exercises: {len(exercises)}")
    print(f"By type: {dict(sorted(type_counts.items()))}")

    if errors:
        print("ERRORS:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("ALL SEED CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
