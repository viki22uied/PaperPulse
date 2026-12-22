"""Configuration loading."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

import yaml

DEFAULT_CONFIG_PATH = Path("paperpulse.yaml")


@dataclass
class Config:
    # What to pull
    source: str = "arxiv"  # arxiv | biorxiv | pubmed
    categories: list[str] = field(default_factory=lambda: ["cs.LG", "cs.CL"])
    keywords: list[str] = field(default_factory=list)
    interests: str = (
        "Machine learning methods for natural language processing, with an "
        "interest in retrieval, embeddings, and practical model evaluation."
    )
    seed_papers: list[str] = field(default_factory=list)
    # Topics to actively rank *down* (e.g. factors you've already worked
    # extensively on), independent of the learned Rocchio profile -- applies
    # even on a cold-start profile with zero feedback yet.
    avoid_topics: list[str] = field(default_factory=list)
    avoid_weight: float = 0.5

    # Ingestion
    max_results: int = 200

    # Ranking
    top_n: int = 5
    diversity: float = 0.3
    min_score: float = 0.0
    embedding_backend: str = "auto"  # auto | hashing | sentence-transformers

    # Alpha cards: extract each finance paper's testable claim (predictor,
    # data, effect sizes, universe, period) so you can see what replicating it
    # would actually take. Offline regex; no effect on non-finance papers.
    alpha_cards: bool = True

    # Download each paper's PDF and read past the abstract (needs the `pdf`
    # extra: pip install paperpulse[pdf]). Much richer alpha cards and trust
    # signals, at one HTTP request and a parse per paper -- so it is off by
    # default. Fails soft per paper: an unreachable PDF just means abstract-only.
    full_text: bool = False

    # Trust signals
    trust: bool = True
    trust_signals: list[str] | None = None  # None => library defaults
    trust_online: bool = False  # enable network checks (links, retractions)
    # Per-signal weight overrides, e.g. {"leakage": 2.0, "peer_review": 0.5}.
    # Signals not listed keep their library-default weight. Lets a quant-focused
    # user emphasise leakage/survivorship_bias/backtest_overfit without forking
    # the signal code, while someone outside finance can turn them back down.
    trust_signal_weights: dict[str, float] = field(default_factory=dict)

    # Known-topics semantic match (opt-in). The default name/alias match is
    # deterministic and exact; this adds an embedding cosine fallback so a
    # paraphrase of a logged topic ("female representation among corporate
    # directors" vs a logged "board diversity") still matches.
    #
    # Requires `embedding_backend` to be a semantic one -- it is INERT with the
    # default hashing backend, which is a bag of n-grams and shares no tokens
    # with a paraphrase (measured: paraphrases score 0.00-0.06 there, so
    # nothing ever clears the threshold). Install the `semantic` extra.
    #
    # 0.35 is the measured max-margin split on the labeled sample in
    # tests/test_known_topics_semantic.py (highest negative 0.29, lowest
    # positive 0.40) with sentence-transformers: tp 5/5, fp 0/7.
    known_topics_semantic: bool = False
    known_topics_semantic_threshold: float = 0.35

    # Region tagging (B1/B2)
    region_filter: list[str] = field(default_factory=list)  # [] => no filter
    region_filter_include_unspecified: bool = True
    # factor/topic name (matches the topics log) -> regions already tested,
    # e.g. {"board diversity": ["USA"]}. A paper on that factor in a region
    # NOT listed here gets a green "untested region" note.
    already_tested_regions: dict[str, list[str]] = field(default_factory=dict)

    # Contradiction mapping
    contradictions: bool = True

    # Summarisation
    use_llm: bool = False
    summary_sentences: int = 3

    # Output / state
    output_dir: str = "digests"
    state_path: str = ".paperpulse_state.json"
    community_db: str = ""  # path to shared SQLite trust store, "" = disabled
    topics_db: str = ""  # path to known/already-tried topics log, "" = disabled
    validation_db: str = ""  # path to prospective flag-validation ledger, "" = disabled
    polarity_db: str = ""  # path to polarity-flip monitor store, "" = disabled
    cz_data_path: str = ""  # path to Chen-Zimmermann summary CSV for oos decay checks

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.exists() else {}
        # The Docker image sets this to a volume, so state outlives the container.
        if os.environ.get("PAPERPULSE_STATE"):
            data["state_path"] = os.environ["PAPERPULSE_STATE"]
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, path: str | Path | None = None) -> Path:
        path = Path(path) if path else DEFAULT_CONFIG_PATH
        path.write_text(yaml.safe_dump(asdict(self), sort_keys=False), encoding="utf-8")
        return path
