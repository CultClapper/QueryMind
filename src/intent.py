"""Local question classification. The held-out set is never loaded here."""

import json
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from .config import PROJECT_ROOT

Intent = Literal["retrieval", "aggregation", "ranking", "grouped_analysis", "comparison"]


class IntentPrediction(BaseModel):
    label: Intent
    confidence: float
    advisory: bool


class IntentClassifier:
    def __init__(self) -> None:
        training = json.loads((PROJECT_ROOT / "data/intent_training.json").read_text(encoding="utf-8"))
        examples = [(label, question) for label, questions in training.items() for question in questions]
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        features = self.vectorizer.fit_transform([question for _, question in examples])
        self.model = LogisticRegression(alpha=0.125, max_iter=500)
        self.model.fit(features, [label for label, _ in examples])

    def predict(self, question: str) -> IntentPrediction:
        features = self.vectorizer.transform([question])
        probabilities = self.model.predict_proba(features)[0]
        best, second = probabilities.argsort()[-2:][::-1]
        confidence = float(probabilities[best])
        return IntentPrediction(
            label=self.model.classes_[best],
            confidence=round(confidence, 4),
            advisory=features.nnz == 0 or confidence < 0.45 or confidence - probabilities[second] < 0.12,
        )


@lru_cache(maxsize=1)
def load_intent_classifier() -> IntentClassifier:
    return IntentClassifier()
