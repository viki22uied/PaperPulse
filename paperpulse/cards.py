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
EXTRACTOR_VERSION = "3"

# One character of the same sentence. A full stop only ends the sentence before
# a space, and not after a common abbreviation, so "3.5x" and "i.i.d. data" stay
# whole.
_IN = (
    r"(?:[^.]|\.(?!\s|$)|(?<=\bi\.i\.d)\.|(?<=\be\.g)\.|(?<=\bi\.e)\."
    r"|(?<=\bet al)\.|(?<=\bvs)\.)"
)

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
    rf"|\b(?:code|implementation|models?|weights)\b{_IN}{{0,40}}?\b(?:is|are)\s+"
    r"(?:publicly\s+|freely\s+|openly\s+)?available"
    rf"|\bwe\s+(?:open[- ]source|release)\b{_IN}{{0,40}}?\b(?:code|models?|weights|implementation)\b",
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
        rf"\b(?:improv|reduc|increas|decreas|outperform|surpass|speed)\w*\b{_IN}{{0,60}}?"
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
    rf"\bwe\s+(?:also\s+|then\s+|further\s+)?(?:prove|establish|derive|characteri[sz]e)\b{_IN}*"
    r"|\btheorem\b",
    re.I,
)
_BOUND = re.compile(
    r"\b(?:upper|lower|regret|generali[sz]ation|error|minimax)\s+bounds?\b"
    r"|\b(?:convergence\s+rates?|rate\s+of\s+convergence|sample\s+complexity)\b"
    r"|(?-i:\\(?:mathcal|widetilde|tilde)\{+(?:\\mathcal\{)?O\}+|\bO)\s*"
    r"\((?:[^()]|\([^()]*\))*\)",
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
    r"\b(?:we|this (?:paper|work|study|article))\s+(?:\w+\s+)?"
    r"(?:proposes?|introduces?|presents?|shows?|proves?|develops?|demonstrates?|finds?|"
    r"stud(?:y|ies)|investigates?|establish(?:es)?|derives?|analy[sz]es?|examines?|"
    rf"characteri[sz]es?|constructs?|describes?|provides?)\b{_IN}*",
    re.I,
)
# Where a clause can start or end: a sentence end, or a comma or semicolon.
_CLAUSE_EDGE = re.compile(r"(?<!i\.i\.d)(?<!e\.g)(?<!i\.e)(?<!et al)(?<!vs)[.?!,;:]\s")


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


def _clip(text: str, limit: int = 300) -> str:
    """Shorten at a word, and never in the middle of a ``$formula$``."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    text = text[:limit].rsplit(" ", 1)[0]
    if text.count("$") % 2:
        text = text[: text.rindex("$")]
    return text.rstrip(" ,;:(") + "…"


def _spans(pattern: re.Pattern[str], text: str) -> list[str]:
    match = pattern.search(text)
    return [_clip(match.group(0))] if match else []


def _clauses(patterns: list[re.Pattern[str]], text: str) -> list[str]:
    """The clause around each pattern's first match, so a result such as
    "by 11.3%" also says what improved. Each clause is listed once."""
    found: list[str] = []
    for pattern in patterns:
        match = pattern.search(text)
        if not match:
            continue
        # An odd number of dollar signs before a comma means it is in a formula.
        edges = [e for e in _CLAUSE_EDGE.finditer(text) if text.count("$", 0, e.start()) % 2 == 0]
        start = max((e.end() for e in edges if e.end() <= match.start()), default=0)
        end = min((e.start() for e in edges if e.start() >= match.end()), default=len(text))
        clause = _clip(text[start:end].rstrip(". "))
        if clause not in found:
            found.append(clause)
    return found


def _claim(text: str) -> str:
    match = _CLAIM.search(text)
    return _clip(match.group(0)) if match else ""


def extract(paper: Paper) -> Card:
    """Build the card that fits this paper's field."""
    abstract = re.sub(r"\\(?:textbf|textit|emph|texttt)\{([^{}]*)\}", r"\1", paper.abstract)
    abstract = " ".join(abstract.split())
    text = f"{paper.title}. {abstract}"
    kind = field_of(paper)

    if kind == "finance":
        found = alpha.extract(paper)
        if found is not None:
            return Card(
                kind="finance",
                claim=_claim(abstract) or found.claim,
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
            claim=_claim(abstract),
            ingredients={
                "proven_result": _spans(_PROVEN, text),
                "bound_or_rate": _clauses([_BOUND], text),
                "assumptions": _clauses([_ASSUMPTIONS], text),
                "numerical_check": _clauses([_NUMERICAL], text),
            },
        )

    return Card(
        kind="ml",
        claim=_claim(abstract),
        ingredients={
            # Authors often put the repository link in the arXiv comment field.
            "code": _spans(_CODE, f"{text} {paper.comment}"),
            "dataset": [name for name, rx in _DATASETS.items() if rx.search(text)],
            "result": _clauses(_RESULTS, text),
            "comparison": _clauses([_COMPARISON], text),
        },
    )
