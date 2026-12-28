"""Tests for the evaluation runner (src/evaluation.py)."""

import json

import pytest

from src.evaluation import (
    EvaluationQuestion,
    evaluate_question,
    load_questions,
    main,
    results_match,
    run_evaluation,
)
from src.executor import SQLExecutor
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline

# Reference questions for the conftest fixture database:
# students 1 Alice(F,CS) 2 Meera(F,CS) 3 Bob(M,CS) 4 Carlos(M,Mech) 5 Diana(F,Mech)
# pets 1 Rex dog, 2 Luna cat, 3 Max dog;
# ownership (student, pet): Alice->Rex, Meera->Max, Bob->Luna.
FIXTURE_QUESTIONS = [
    EvaluationQuestion(
        id="qf1",
        question="Which students own dogs?",
        expected_sql=(
            "SELECT s.name FROM students s "
            "JOIN student_pets sp ON s.student_id = sp.student_id "
            "JOIN pets p ON sp.pet_id = p.pet_id "
            "WHERE p.pet_type = 'dog' ORDER BY s.name"
        ),
        expected_result=[["Alice"], ["Meera"]],
        difficulty="easy",
        intent="JOIN_QUERY",
    ),
    EvaluationQuestion(
        id="qf2",
        question="How many pets are there?",
        expected_sql="SELECT COUNT(*) FROM pets",
        expected_result=[[3]],
        difficulty="easy",
        intent="COUNT",
    ),
    EvaluationQuestion(
        id="qf3",
        question="Which pets does Alice own?",
        expected_sql=(
            "SELECT p.pet_name FROM pets p "
            "JOIN student_pets sp ON p.pet_id = sp.pet_id "
            "JOIN students s ON sp.student_id = s.student_id "
            "WHERE s.name = 'Alice' ORDER BY p.pet_name"
        ),
        expected_result=[["Rex"]],
        difficulty="medium",
        intent="JOIN_QUERY",
    ),
]

CORRECT_SQL = {q.question: q.expected_sql for q in FIXTURE_QUESTIONS}

# A SQL string that parses safely but fails at execution time, which is
# what pushes the pipeline into the refinement path.
BROKEN_SQL = "SELECT no_such_column FROM pets"


def _question_in_prompt(prompt: str) -> str:
    """Extract the question text embedded in a rendered prompt."""
    marker = "Question:\n"
    start = prompt.find(marker)
    assert start != -1, f"prompt has no question: {prompt[:80]!r}"
    start += len(marker)
    end = prompt.find("\n\n", start)
    return (prompt[start:] if end == -1 else prompt[start:end]).strip()


def _responder(generate_sql=None, correct_with=None):
    """Build a FakeLLMClient responder for deterministic pipeline runs.

    generate_sql: callable question -> SQL for generation prompts.
    correct_with: callable question -> SQL for correction prompts
        (defaults to the canonical SQL for every question).
    """

    def respond(prompt: str) -> str:
        if prompt.startswith("Return one corrected SELECT query only"):
            if correct_with is not None:
                return correct_with(_question_in_prompt(prompt))
            return CORRECT_SQL[_question_in_prompt(prompt)]
        if prompt.startswith("Return the SQL query only"):
            if generate_sql is not None:
                return generate_sql(_question_in_prompt(prompt))
            return CORRECT_SQL[_question_in_prompt(prompt)]
        if prompt.startswith("Identify the likely"):
            return "The SQL references a column that does not exist."
        return "It reads the matching rows and returns them."

    return respond


def _pipeline(db_path, db_schema, responder, max_refinement_attempts=None):
    return QueryMindPipeline(
        client=FakeLLMClient(responder=responder),
        schema=db_schema,
        executor=SQLExecutor(db_path),
        max_refinement_attempts=max_refinement_attempts,
        enable_explanation=False,
    )


# ---------------------------------------------------------------------------
# Dataset loading and integrity
# ---------------------------------------------------------------------------


def test_load_questions_from_default_dataset():
    questions = load_questions()
    assert [q.id for q in questions] == [f"q{i}" for i in range(1, 9)]
    assert len({q.id for q in questions}) == len(questions)


def test_dataset_questions_are_well_formed():
    for question in load_questions():
        assert question.question.strip()
        assert question.expected_sql.strip()
        assert question.expected_result, question.id
        assert question.difficulty in {"easy", "medium", "hard"}, question.id
        assert question.intent.strip(), question.id


def test_dataset_ground_truth_matches_sample_database(regression_db_path):
    """Every expected_result must equal its expected_sql on sample.db."""
    executor = SQLExecutor(regression_db_path)
    for question in load_questions():
        execution = executor.execute(question.expected_sql)
        assert execution.success, f"{question.id}: {execution.error}"
        assert results_match(execution.rows, question.expected_result), question.id


def test_load_questions_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_questions(tmp_path / "nope.json")


@pytest.mark.parametrize("payload", ["{}", "[]"])
def test_load_questions_rejects_invalid_datasets(tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError):
        load_questions(path)


# ---------------------------------------------------------------------------
# results_match
# ---------------------------------------------------------------------------


def test_results_match_is_order_insensitive():
    assert results_match([["Alice"], ["Meera"]], [["Meera"], ["Alice"]])
    assert results_match([["Alice", 2]], [["Alice", 2]])


def test_results_match_empty_rows():
    assert results_match([], [])


def test_results_match_none_never_matches():
    assert not results_match(None, [])
    assert not results_match([], None)
    assert not results_match(None, None)


def test_results_match_detects_mismatches():
    assert not results_match([[1]], [[2]])
    assert not results_match([["Alice"]], [["Alice", 2]])
    assert not results_match([["Alice"], ["Alice"]], [["Alice"]])


def test_results_match_normalizes_tuples():
    assert results_match([("Alice", 2)], [["Alice", 2]])


# ---------------------------------------------------------------------------
# run_evaluation metric scenarios
# ---------------------------------------------------------------------------


def test_run_evaluation_all_first_pass_correct(db_path, db_schema):
    pipeline = _pipeline(db_path, db_schema, _responder())
    report = run_evaluation(pipeline, FIXTURE_QUESTIONS)

    assert report.total == 3
    assert report.execution_success_rate == 1.0
    assert report.execution_accuracy == 1.0
    assert report.first_pass_accuracy == 1.0
    assert report.refined_accuracy == 0.0
    assert report.average_refinement_attempts == 0.0
    assert all(o.attempts == 1 and o.first_pass for o in report.outcomes)


def test_run_evaluation_refined_success(db_path, db_schema):
    def generate(question: str) -> str:
        if question == "How many pets are there?":
            return BROKEN_SQL  # executes -> refinement path
        return CORRECT_SQL[question]

    pipeline = _pipeline(db_path, db_schema, _responder(generate_sql=generate))
    report = run_evaluation(pipeline, FIXTURE_QUESTIONS)

    assert report.execution_success_rate == 1.0
    assert report.execution_accuracy == 1.0
    assert report.first_pass_correct == 2
    assert report.first_pass_accuracy == pytest.approx(2 / 3)
    assert report.refined_correct == 1
    assert report.refined_accuracy == pytest.approx(1 / 3)
    assert report.average_refinement_attempts == pytest.approx(1 / 3)

    refined = next(o for o in report.outcomes if o.id == "qf2")
    assert refined.success and refined.correct and refined.refined
    assert refined.attempts == 2


def test_run_evaluation_wrong_but_successful_sql(db_path, db_schema):
    """Executing is not the same as being right."""

    def generate(question: str) -> str:
        if question == "Which pets does Alice own?":
            return "SELECT COUNT(*) FROM pets"  # runs fine, wrong answer
        return CORRECT_SQL[question]

    pipeline = _pipeline(db_path, db_schema, _responder(generate_sql=generate))
    report = run_evaluation(pipeline, FIXTURE_QUESTIONS)

    assert report.execution_success_rate == 1.0
    assert report.execution_accuracy == pytest.approx(2 / 3)
    assert report.first_pass_correct == 2

    wrong = next(o for o in report.outcomes if o.id == "qf3")
    assert wrong.success and not wrong.correct
    assert not wrong.first_pass and not wrong.refined
    assert wrong.error is None


def test_run_evaluation_unfixable_failure(db_path, db_schema):
    pipeline = _pipeline(
        db_path,
        db_schema,
        _responder(generate_sql=lambda q: BROKEN_SQL, correct_with=lambda q: BROKEN_SQL),
        max_refinement_attempts=2,
    )
    report = run_evaluation(pipeline, FIXTURE_QUESTIONS[:1])

    assert report.execution_success_rate == 0.0
    assert report.execution_accuracy == 0.0
    assert report.average_refinement_attempts == pytest.approx(2.0)

    outcome = report.outcomes[0]
    assert not outcome.success and not outcome.correct
    assert outcome.attempts == 3  # 1 generation + 2 refinement attempts
    assert outcome.error


def test_run_evaluation_rejects_empty_question_set(db_path, db_schema):
    pipeline = _pipeline(db_path, db_schema, _responder())
    with pytest.raises(ValueError):
        run_evaluation(pipeline, [])


def test_evaluate_question_isolates_pipeline_crash(db_path, db_schema):
    class ExplodingPipeline:
        def run(self, question):
            raise RuntimeError("boom")

    outcome = evaluate_question(ExplodingPipeline(), FIXTURE_QUESTIONS[0])
    assert not outcome.success and not outcome.correct
    assert outcome.attempts == 0
    assert outcome.error == "boom"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_main_prints_report(db_path, db_schema, tmp_path, capsys):
    dataset = tmp_path / "questions.json"
    payload = [json.loads(FIXTURE_QUESTIONS[1].model_dump_json())]
    dataset.write_text(json.dumps(payload), encoding="utf-8")

    pipeline = _pipeline(db_path, db_schema, _responder())
    exit_code = main(argv=["--questions", str(dataset)], pipeline=pipeline)

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "Execution success rate:" in output
    assert "100.0%" in output
    assert "First-pass accuracy:" in output
