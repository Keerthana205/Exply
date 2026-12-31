import json

from app.ai.redact import redact_secrets
from app.evaluate.evaluator import evaluate_explain_code


class _FakeAI:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        self.prompts.append(prompt)
        return json.dumps(
            {
                "checklist": [{"item": "Explains assignment", "met": True, "note": "Good."}],
                "feedback": "Nice explanation.",
                "misconception_code": None,
            }
        )


def test_redacts_prefixed_and_json_secret_assignments() -> None:
    assert redact_secrets('DB_PASSWORD = "super-secret-value"') == 'DB_PASSWORD = "[REDACTED]"'
    assert redact_secrets("client_secret: 'my-oauth-secret'") == "client_secret: '[REDACTED]'"
    assert redact_secrets('SECRET_KEY = "django-secret-123"') == 'SECRET_KEY = "[REDACTED]"'
    assert redact_secrets('{"password": "correct-horse-battery"}') == '{"password": "[REDACTED]"}'


def test_leaves_non_secret_assignments_unchanged() -> None:
    assert redact_secrets("token_count = 5") == "token_count = 5"
    assert redact_secrets('password = input("Enter: ")') == 'password = input("Enter: ")'


def test_evaluator_redacts_learner_answer_before_calling_ai() -> None:
    fake_ai = _FakeAI()
    evaluate_explain_code(
        answer='It sets DB_PASSWORD = "hunter2abc" before connecting.',
        prompt={"question": "What does this do?", "code": "x = 1"},
        answer_key={"checklist": ["Explains assignment"]},
        ai=fake_ai,
    )
    assert len(fake_ai.prompts) == 1
    assert "hunter2abc" not in fake_ai.prompts[0]
    assert 'DB_PASSWORD = "[REDACTED]"' in fake_ai.prompts[0]
