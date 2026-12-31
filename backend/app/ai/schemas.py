from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ALLOWED_CONCEPTS: tuple[str, ...] = (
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
)
ALLOWED_CONCEPT_SET: frozenset[str] = frozenset(ALLOWED_CONCEPTS)

MAX_CODE_CHARS = 8000
MAX_CODE_LINES = 200
MAX_TEXT_CHARS = 4000
MAX_ERROR_CHARS = 6000


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    start_line: int = Field(ge=1)
    file_name: str = Field(min_length=1, max_length=255)
    question: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    session_id: str | None = None


class LineNote(BaseModel):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    what: str = Field(min_length=1)
    why: str = Field(min_length=1)


class ExplainOutput(BaseModel):
    summary: str = Field(min_length=1)
    notes: list[LineNote] = Field(min_length=1)
    flow: list[str] = Field(default_factory=list)
    concept_codes: list[str] = Field(default_factory=list)
    check_question: str = Field(min_length=1)


class MentorTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    code: str | None = None
    session_id: str | None = None
    just_explain: bool = False


class MentorOutput(BaseModel):
    message: str = Field(min_length=1)
    move: Literal["question", "correct", "example", "explain"]
    learner_stuck: bool = False
    concept_codes: list[str] = Field(default_factory=list)
    misconception_code: str | None = None


class DebugRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["diagnostic", "runtime"]
    error_text: str = Field(min_length=1)
    code_excerpt: str = Field(default="")
    excerpt_start_line: int = Field(default=1, ge=1)
    session_id: str | None = None


class DebugOutput(BaseModel):
    meaning: str = Field(min_length=1)
    likely_cause: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=1)
    question: str = Field(min_length=1)
    prevention: str = Field(min_length=1)
    concept_codes: list[str] = Field(default_factory=list)
    certainty: Literal["likely", "possible"] = "likely"


class HintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = None
    exercise_id: str | None = None
    expected_level: int = Field(ge=1, le=5)
    confirm_full: bool = False


class HintOutput(BaseModel):
    level: int = Field(ge=1, le=5)
    content: str = Field(min_length=1)


EXERCISE_TYPES: tuple[str, ...] = (
    "predict_output",
    "mcq",
    "find_bug",
    "fill_blank",
    "explain_code",
    "coding_problem",
)
ExerciseType = Literal[
    "predict_output",
    "mcq",
    "find_bug",
    "fill_blank",
    "explain_code",
    "coding_problem",
]


class ExerciseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concept_code: str | None = None
    type: ExerciseType | None = None
    difficulty: int | None = Field(default=None, ge=1, le=3)
    source: Literal["seed", "generated", "auto"] = "auto"
    exclude_ids: list[str] = Field(default_factory=list, max_length=100)


class GeneratedExerciseOutput(BaseModel):
    type: ExerciseType
    concept_code: str = Field(min_length=1)
    difficulty: int = Field(ge=1, le=3)
    prompt: dict[str, object]
    answer_key: dict[str, object]


class AttemptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    idempotency_key: str = Field(min_length=8, max_length=64)


class ChecklistItemResult(BaseModel):
    item: str = Field(min_length=1)
    met: bool
    reason: str = Field(min_length=1)


class GradeOutput(BaseModel):
    checklist: list[ChecklistItemResult] = Field(min_length=1)
    feedback: str = Field(min_length=1)
    misconception_code: str | None = None
