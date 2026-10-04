"""Evaluation runner for QueryMind.

Measures how well the pipeline answers a set of reference questions
(see PROJECT_CONTEXT.md sections 13-14). The dataset lives in
``data/evaluation_questions.json`` and each entry carries the question,
a canonical SQL answer and the expected result rows.

Metrics (sections 13.1-13.5):

1. execution success rate  - share of questions whose SQL executes
2. execution accuracy      - share whose results match the expected rows
3. first-pass accuracy     - share correct on the first attempt
4. refined accuracy        - share correct only after refinement
5. average refinement attempts - mean refinement cycles per question

Per section 14, correctness is judged by comparing execution RESULTS,
not SQL strings: different SQL queries can be logically equivalent, so
``results_match`` compares rows as an order-insensitive multiset.

Run it with::

    python -m src.evaluation            # uses the configured provider
    LLM_PROVIDER=fake python -m src.evaluation   # deterministic, no key
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .config import PROJECT_ROOT
from .pipeline import QueryMindPipeline

DEFAULT_QUESTIONS_PATH = PROJECT_ROOT / "data" / "evaluation_questions.json"


class EvaluationQuestion(BaseModel):
    """One reference question with its ground truth."""

    id: str
    question: str
    expected_sql: str
    expected_result: list[list[Any]]
    difficulty: str = "medium"
    intent: str = "UNKNOWN"


class QuestionOutcome(BaseModel):
    """Outcome of evaluating a single question."""

    id: str
    question: str
    difficulty: str
    intent: str
    expected_sql: str
    predicted_sql: str | None = None
    success: bool = False
    correct: bool = False
    first_pass: bool = False
    refined: bool = False
    attempts: int = 0
    error: str | None = None


class EvaluationReport(BaseModel):
    """Aggregate evaluation metrics over a question set (section 13)."""

    total: int
    execution_successes: int
    correct: int
    first_pass_correct: int
    refined_correct: int
    refinement_attempts: int
    execution_success_rate: float
    execution_accuracy: float
    first_pass_accuracy: float
    refined_accuracy: float
    average_refinement_attempts: float
    outcomes: list[QuestionOutcome] = Field(default_factory=list)


def load_questions(path: Path | str | None = None) -> list[EvaluationQuestion]:
    """Load the evaluation dataset.

    Args:
        path: Path to the dataset JSON file. Defaults to
            ``data/evaluation_questions.json`` in the project root.

    Returns:
        The parsed questions.

    Raises:
        FileNotFoundError: If the dataset file does not exist.
        ValueError: If the file is not a non-empty JSON array.
    """
    path = Path(path) if path is not None else DEFAULT_QUESTIONS_PATH
    if not path.exists():
        raise FileNotFoundError(f"Evaluation dataset not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(
            f"Evaluation dataset must be a non-empty JSON array: {path}"
        )
    return [EvaluationQuestion.model_validate(item) for item in data]


def _row_key(row: list[Any]) -> str:
    """A stable, type-tolerant sort key for a result row."""
    return json.dumps(row, sort_keys=True, default=str)


def results_match(
    actual: list[list[Any]] | None, expected: list[list[Any]] | None
) -> bool:
    """Compare result rows as an order-insensitive multiset.

    Row order is ignored because SQL without ORDER BY makes no ordering
    guarantee (section 14). ``None`` (no rows, e.g. a failed execution)
    never matches anything, not even an empty list.
    """
    if actual is None or expected is None:
        return False
    normalized_actual = [list(row) for row in actual]
    normalized_expected = [list(row) for row in expected]
    return sorted(normalized_actual, key=_row_key) == sorted(
        normalized_expected, key=_row_key
    )


def evaluate_question(
    pipeline: QueryMindPipeline, question: EvaluationQuestion
) -> QuestionOutcome:
    """Run one question through the pipeline and classify the outcome.

    A unexpected exception in the pipeline is recorded as a failed
    outcome instead of aborting the whole evaluation run: one bad
    question must not kill the rest of the dataset.
    """
    try:
        result = pipeline.run(question.question)
        predicted_sql = result.sql
        success = result.success
        attempts = result.attempts
        error = result.error
        correct = success and results_match(result.rows, question.expected_result)
    except Exception as exc:  # keep the run alive; record and move on
        predicted_sql, success, attempts, error = None, False, 0, str(exc)
        correct = False

    return QuestionOutcome(
        id=question.id,
        question=question.question,
        difficulty=question.difficulty,
        intent=question.intent,
        expected_sql=question.expected_sql,
        predicted_sql=predicted_sql,
        success=success,
        correct=correct,
        first_pass=attempts == 1 and correct,
        refined=attempts > 1 and correct,
        attempts=attempts,
        error=error,
    )


def run_evaluation(
    pipeline: QueryMindPipeline, questions: list[EvaluationQuestion]
) -> EvaluationReport:
    """Evaluate the pipeline on a question set and compute the metrics.

    Average refinement attempts is the mean of ``max(attempts - 1, 0)``
    over all questions: 0 for first-pass successes and pre-execution
    failures, one per refinement cycle otherwise.
    """
    if not questions:
        raise ValueError("Cannot evaluate an empty question set")

    outcomes = [evaluate_question(pipeline, q) for q in questions]
    total = len(outcomes)
    successes = sum(o.success for o in outcomes)
    correct = sum(o.correct for o in outcomes)
    first_pass = sum(o.first_pass for o in outcomes)
    refined = sum(o.refined for o in outcomes)
    refinement_total = sum(max(o.attempts - 1, 0) for o in outcomes)

    return EvaluationReport(
        total=total,
        execution_successes=successes,
        correct=correct,
        first_pass_correct=first_pass,
        refined_correct=refined,
        refinement_attempts=refinement_total,
        execution_success_rate=successes / total,
        execution_accuracy=correct / total,
        first_pass_accuracy=first_pass / total,
        refined_accuracy=refined / total,
        average_refinement_attempts=refinement_total / total,
        outcomes=outcomes,
    )


def _yes_no(value: bool) -> str:
    return "yes" if value else "no"


def print_report(report: EvaluationReport) -> None:
    """Print a per-question table plus the summary metrics."""
    print(f"QueryMind evaluation - {report.total} question(s)\n")
    header = (
        f"{'id':<6} {'difficulty':<10} {'intent':<13} "
        f"{'ok':<4} {'correct':<8} {'att':>4}  question"
    )
    print(header)
    print("-" * len(header))
    for outcome in report.outcomes:
        print(
            f"{outcome.id:<6} {outcome.difficulty:<10} {outcome.intent:<13} "
            f"{_yes_no(outcome.success):<4} {_yes_no(outcome.correct):<8} "
            f"{outcome.attempts:>4}  {outcome.question}"
        )
        if outcome.error:
            print(f"{'':<6} error: {outcome.error}")
    print()
    print(f"Execution success rate:      {report.execution_success_rate:>7.1%}"
          f"  ({report.execution_successes}/{report.total})")
    print(f"Execution accuracy:          {report.execution_accuracy:>7.1%}"
          f"  ({report.correct}/{report.total})")
    print(f"First-pass accuracy:         {report.first_pass_accuracy:>7.1%}"
          f"  ({report.first_pass_correct}/{report.total})")
    print(f"Refined accuracy:            {report.refined_accuracy:>7.1%}"
          f"  ({report.refined_correct}/{report.total})")
    print(f"Average refinement attempts: "
          f"{report.average_refinement_attempts:>7.2f}")


def main(
    argv: list[str] | None = None, pipeline: QueryMindPipeline | None = None
) -> int:
    """CLI entry point: evaluate the pipeline and print the report."""
    parser = argparse.ArgumentParser(
        description="Evaluate the QueryMind pipeline on a reference question set."
    )
    parser.add_argument(
        "--questions",
        default=str(DEFAULT_QUESTIONS_PATH),
        help="Path to the evaluation dataset JSON (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    if pipeline is None:
        pipeline = QueryMindPipeline()
    questions = load_questions(args.questions)
    report = run_evaluation(pipeline, questions)
    print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
