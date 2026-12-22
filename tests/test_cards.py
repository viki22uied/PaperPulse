from pathlib import Path

import pytest

from paperpulse import cards
from paperpulse.models import Paper
from paperpulse.warehouse.load import read_atom_file

SAMPLE = Path(__file__).parent / "fixtures" / "arxiv_sample.xml"


def _found(card: cards.Card) -> set[str]:
    return {name for name, values in card.ingredients.items() if values}


def _ml(abstract: str, comment: str = "") -> cards.Card:
    return cards.extract(
        Paper(id="1", title="T", abstract=abstract, categories=["cs.LG"], comment=comment)
    )


@pytest.mark.parametrize(
    "category, kind",
    [
        ("cs.LG", "ml"),
        ("stat.ML", "ml"),
        ("math.OC", "theory"),
        ("stat.TH", "theory"),
        ("q-fin.PM", "finance"),
        ("econ.EM", "finance"),
    ],
)
def test_card_kind_follows_primary_category(category: str, kind: str) -> None:
    assert cards.field_of(Paper(id="1", title="", abstract="", categories=[category])) == kind


def test_sample_papers_get_expected_cards() -> None:
    found = {p.id: cards.extract(p) for p in read_atom_file(str(SAMPLE))}
    assert _found(found["2612.00001v1"]) == {"code", "dataset", "result", "comparison"}
    assert _found(found["2612.00002v1"]) == set()
    assert _found(found["2612.00003v1"]) == {"code", "dataset", "result"}
    assert _found(found["2612.00004v1"]) == {
        "proven_result", "bound_or_rate", "assumptions", "numerical_check",
    }
    assert _found(found["2612.00006v1"]) == {"data_source", "effect_size", "market", "period"}
    assert all(len(card.ingredients) == 4 for card in found.values())


def test_finance_paper_without_a_market_claim_uses_the_ml_card() -> None:
    paper = Paper(id="1", title="On graphs", abstract="We study graphs.", categories=["econ.EM"])
    assert cards.extract(paper).kind == "ml"


def test_promised_code_does_not_count_as_available() -> None:
    assert "code" not in _found(_ml("Code will be released upon acceptance."))
    assert "code" in _found(_ml("We release our code."))
    assert "code" in _found(_ml("We study models.", "https://github.com/a/b"))


def test_dataset_names_match_whole_words_only() -> None:
    assert "dataset" not in _found(_ml("We glue parts together and reach a goal."))
    assert _ml("We test on SuperGLUE.").ingredients["dataset"] == ["SuperGLUE"]
    assert _ml("We test on CIFAR-100.").ingredients["dataset"] == ["CIFAR-100"]


def test_a_bare_number_is_not_a_result() -> None:
    assert "result" not in _found(_ml("We train 12 models for 30% of the budget."))


def test_a_decimal_point_does_not_end_the_claim() -> None:
    card = _ml("We introduce a retriever that is 3.5x faster than prior work. It is small.")
    assert card.claim == "We introduce a retriever that is 3.5x faster than prior work"


def test_abbreviations_do_not_end_the_claim() -> None:
    card = _ml("We prove optimality under mixture-i.i.d. noise for all graders. More text.")
    assert card.claim == "We prove optimality under mixture-i.i.d. noise for all graders"


def test_a_result_says_what_improved_and_is_listed_once() -> None:
    card = _ml("In tests, DualSpec improves NDCG@10 by 11.3%, and it is small.")
    assert card.ingredients["result"] == ["DualSpec improves NDCG@10 by 11.3%"]


def test_a_comparison_says_what_was_compared() -> None:
    card = _ml("We test it. It outperforms BM25 on long queries. It is small.")
    assert card.ingredients["comparison"] == ["It outperforms BM25 on long queries"]


def test_a_rate_keeps_its_whole_formula() -> None:
    abstract = r"The method has regret $O(\sqrt{T}, \log(d))$ in this setting, which is new."
    card = cards.extract(Paper(id="1", title="T", abstract=abstract, categories=["math.OC"]))
    assert card.ingredients["bound_or_rate"] == [
        r"The method has regret $O(\sqrt{T}, \log(d))$ in this setting"
    ]


def test_long_text_is_cut_at_a_word_and_outside_formulas() -> None:
    claim = _ml("We show " + "word " * 57 + "$a + b + c + d + e$ and more.").claim
    assert claim.endswith("word…")
    assert len(claim) <= 301


def test_latex_text_commands_are_removed() -> None:
    assert _ml(r"We introduce \textbf{fast pruning} here.").claim == "We introduce fast pruning here"
