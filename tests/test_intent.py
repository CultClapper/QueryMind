import json

from src.config import CHINOOK_PATH, PROJECT_ROOT
from src.executor import SQLExecutor
from src.intent import IntentPrediction, load_intent_classifier
from src.llm_client import FakeLLMClient
from src.pipeline import QueryMindPipeline
from src.query_guidance import query_guidance
from src.schema import extract_schema


def test_balanced_training_and_held_out_accuracy():
    train = json.loads((PROJECT_ROOT / "data/intent_training.json").read_text())
    held_out = json.loads((PROJECT_ROOT / "data/intent_holdout.json").read_text())
    assert set(train) == set(held_out)
    assert len({len(v) for v in train.values()}) == 1
    assert {q.casefold() for v in train.values() for q in v}.isdisjoint(
        q.casefold() for v in held_out.values() for q in v
    )
    classifier = load_intent_classifier()
    correct = sum(classifier.predict(q).label == label for label, qs in held_out.items() for q in qs)
    assert correct >= 20


def test_unknown_question_is_advisory_and_adds_no_label_driven_hints():
    classifier = load_intent_classifier()
    prediction = classifier.predict("zzyqx flrrqp")
    assert prediction.advisory and prediction.confidence <= 0.25
    schema = extract_schema(CHINOOK_PATH)
    assert query_guidance("zzyqx flrrqp", prediction, schema) == []


def test_mixed_intent_rules_use_question_and_existing_schema():
    prediction = IntentPrediction(label="retrieval", confidence=0.25, advisory=True)
    question = "Compare the top three countries by total revenue"
    hints = query_guidance(question, prediction, extract_schema(CHINOOK_PATH))
    assert any("GROUP BY" in hint for hint in hints)
    assert any("ORDER BY" in hint and "LIMIT" in hint for hint in hints)
    assert any("both sides" in hint for hint in hints)
    assert any("line-item" in hint for hint in hints)


def test_guidance_and_intent_use_only_one_generation_call():
    question = "What is the average duration in milliseconds per genre?"
    sql = "SELECT Genre.Name, AVG(Track.Milliseconds) FROM Track JOIN Genre USING (GenreId) GROUP BY Genre.GenreId"
    for enabled in (False, True):
        client = FakeLLMClient(responses=[sql])
        result = QueryMindPipeline(
            client=client, executor=SQLExecutor(CHINOOK_PATH),
            enable_guidance=enabled, enable_explanation=False,
        ).run(question)
        assert result.success and result.intent is not None
        assert len(client.calls) == 1
        assert ("Guidance:" in client.calls[0]) == enabled
        assert bool(result.guidance) == enabled
