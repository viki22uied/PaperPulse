"""Information cards: what can you actually use from this paper?

An alpha card (:mod:`paperpulse.alpha`) answers that for finance. This module
extends the idea to machine learning and theory papers. Each kind of paper is
checked for four ingredients that make it usable:

* finance: data source, effect size, market, sample period
* ml:      code, dataset, measured result, comparison
* theory:  proven result, bound or rate, assumptions, numerical check

The extractor only records what it found. Scoring happens in the warehouse, so
the rule lives in one place. Like alpha cards, this reads the abstract with
regular expressions: a missing ingredient means "not stated there".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import alpha
from .models import Paper

# Bump when extraction rules change. The warehouse keeps cards per version, so
# old and new rules can be compared on the same papers.
EXTRACTOR_VERSION = "2"

# In the patterns below, (?:[^.]|\.(?=\d)) means "stay in this sentence": any
# character but a full stop, though the dot in a number like 3.5 is fine.

DATASETS = [
    "ImageNet", "CIFAR-10", "CIFAR-100", "MNIST", "COCO", "KITTI", "LAION",
    "SQuAD", "SuperGLUE", "GLUE", "MMLU", "GSM8K", "HumanEval", "MBPP", "GPQA",
    "AIME", "BIG-bench", "HellaSwag", "TruthfulQA", "SWE-bench", "HotpotQA",
    "MS MARCO", "BEIR", "MTEB", "WikiText", "LibriSpeech", "MuJoCo", "Atari",
    "D4RL", "MovieLens", "MIMIC-III", "MIMIC-IV", "Kaggle",
]
_DATASETS = {
    name: re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w])", re.I if len(name) > 5 else 0)
    for name in DATASETS
}

_CODE = re.compile(
    r"(?:github\.com|gitlab\.com|huggingface\.co)/[\w./-]*\w"
    r"|\b(?:code|implementation|models?|weights)\b(?:[^.]|\.(?=\d)){0,40}?\b(?:is|are)\s+"
    r"(?:publicly\s+|freely\s+|openly\s+)?available"
    r"|\bwe\s+(?:open[- ]source|release)\b(?:[^.]|\.(?=\d)){0,40}?\b(?:code|models?|weights|implementation)\b",
    re.I,
)
_METRIC = (
    r"accuracy|F1(?:[- ]score)?|BLEU|ROUGE|AUC|AUROC|mAP|NDCG(?:@\d+)?|MRR|recall|"
    r"precision|perplexity|RMSE|MAE|MSE|error rate|win rate"
)
_RESULTS = [
    re.compile(rf"\b(?:{_METRIC})\s+(?:score\s+)?(?:of|by|to|=)\s*\d+(?:\.\d+)?\s*%?", re.I),
    re.compile(rf"\d+(?:\.\d+)?\s*%\s+(?:\w+\s+)?(?:{_METRIC})\b", re.I),
    re.compile(
        r"\b(?:improv|reduc|increas|decreas|outperform|surpass|speed)\w*\b(?:[^.]|\.(?=\d)){0,60}?"
        r"\bby\s+(?:up\s+to\s+|over\s+)?\d+(?:\.\d+)?\s*(?:%|x|×)",
        re.I,
    ),
    re.compile(r"\b\d+(?:\.\d+)?\s*(?:x|×)\s+(?:faster|speed-?up|smaller|fewer|cheaper)", re.I),
]
_COMPARISON = re.compile(
    r"\b(?:outperform\w*|surpass\w*|baselines?|state[- ]of[- ]the[- ]art|"
    r"compar(?:ed|able|ison)\s+(?:to|with))\b",
    re.I,
)

_PROVEN = re.compile(
    r"\bwe\s+(?:also\s+|then\s+|further\s+)?(?:prove|establish|derive|characteri[sz]e)\b(?:[^.]|\.(?=\d)){0,90}"
    r"|\btheorem\b",
    re.I,
)
_BOUND = re.compile(
    r"\b(?:upper|lower|regret|generali[sz]ation|error|minimax)\s+bounds?\b"
    r"|\b(?:convergence\s+rates?|rate\s+of\s+convergence|sample\s+complexity)\b"
    r"|(?:\\mathcal\{O\}|\\tilde\{O\}|\bO)\s*\(",
    re.I,
)
_ASSUMPTIONS = re.compile(
    r"\bunder\s+(?:\w+\s+){0,4}(?:assumptions?|conditions?)\b|\bassum(?:e|ing)\s+that\b"
    r"|\b(?:Lipschitz|strongly\s+convex|non-?convex|sub-?Gaussian|i\.i\.d\.)",
    re.I,
)
_NUMERICAL = re.compile(
    r"\b(?:numerical|simulation|synthetic)\s+(?:experiments?|stud(?:y|ies)|results?|examples?)\b"
    r"|\b(?:experiments?|simulations?)\s+(?:\w+\s+){0,3}"
    r"(?:confirm|support|validate|illustrate|demonstrate|show)",
    re.I,
)

_CLAIM = re.compile(
    r"\b(?:we|this paper)\s+(?:\w+\s+)?"
    r"(?:proposes?|introduces?|presents?|shows?|proves?|develops?|demonstrates?|finds?)\b(?:[^.]|\.(?=\d))*",
    re.I,
)


@dataclass
class Card:
    """What one paper states, as ``ingredient -> values found``."""

    kind: str  # finance | ml | theory
    claim: str = ""
    ingredients: dict[str, list[str]] = field(default_factory=dict)


def field_of(paper: Paper) -> str:
    """Which card fits, from the primary (first-listed) category."""
    primary = paper.categories[0] if paper.categories else ""
    archive = primary.split(".", 1)[0]
    if archive in {"q-fin", "econ"}:
        return "finance"
    if archive in {"math", "math-ph"} or primary == "stat.TH":
        return "theory"
    return "ml"


def _spans(pattern: re.Pattern[str], text: str) -> list[str]:
    match = pattern.search(text)
    return [" ".join(match.group(0).split())] if match else []


def _claim(text: str) -> str:
    match = _CLAIM.search(text)
    return " ".join(match.group(0).split())[:300] if match else ""


def extract(paper: Paper) -> Card:
    """Build the card that fits this paper's field."""
    text = f"{paper.title}. {paper.abstract}"
    kind = field_of(paper)

    if kind == "finance":
        found = alpha.extract(paper)
        if found is not None:
            return Card(
                kind="finance",
                claim=found.claim or _claim(paper.abstract),
                ingredients={
                    "data_source": found.data_sources,
                    "effect_size": found.effects,
                    "market": found.universe,
                    "period": [found.period] if found.period else [],
                },
            )
        kind = "ml"  # finance category, but no market claim to card

    if kind == "theory":
        return Card(
            kind="theory",
            claim=_claim(paper.abstract),
            ingredients={
                "proven_result": _spans(_PROVEN, text),
                "bound_or_rate": _spans(_BOUND, text),
                "assumptions": _spans(_ASSUMPTIONS, text),
                "numerical_check": _spans(_NUMERICAL, text),
            },
        )

    return Card(
        kind="ml",
        claim=_claim(paper.abstract),
        ingredients={
            # Authors often put the repository link in the arXiv comment field.
            "code": _spans(_CODE, f"{text} {paper.comment}"),
            "dataset": [name for name, rx in _DATASETS.items() if rx.search(text)],
            "result": [s for rx in _RESULTS for s in _spans(rx, text)],
            "comparison": _spans(_COMPARISON, text),
        },
    )
