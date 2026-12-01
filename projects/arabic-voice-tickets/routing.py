import json
import re
import unicodedata
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

ROOT = Path(__file__).parent


def normalize(text):
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = text.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ـ": ""}))
    return " ".join(re.findall(r"\w+", text.casefold()))


class Router:
    def __init__(self):
        data = json.loads((ROOT / "training.json").read_text(encoding="utf8"))
        self.model = make_pipeline(
            TfidfVectorizer(preprocessor=normalize, analyzer="char_wb", ngram_range=(2, 4)),
            LogisticRegression(C=8, random_state=7, max_iter=400),
        )
        self.model.fit([item for group in data.values() for item in group],
                       [label for label, group in data.items() for _ in group])

    def route(self, text):
        probabilities = self.model.predict_proba([text])[0]
        first, second = probabilities.argsort()[-2:][::-1]
        confidence = float(probabilities[first])
        candidate = str(self.model.classes_[first])
        destination = candidate if confidence >= 0.54 and confidence - probabilities[second] >= 0.12 else "review"
        return {"destination": destination, "suggestion": candidate, "confidence": round(confidence, 4)}
