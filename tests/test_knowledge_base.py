"""Retrieval step of the assistant's RAG answers (knowledge_base.search)."""

import knowledge_base
from knowledge_base import DOCUMENTS, search


def test_relevant_question_retrieves_the_matching_document_first():
    results = search("Which languages does the bot support?")
    assert results
    assert results[0].doc_id == "languages"


def test_payment_question_finds_the_stars_document():
    ids = [d.doc_id for d in search("How do Telegram Stars payments work here?")]
    assert "pricing_demo" in ids


def test_unrelated_question_returns_no_context():
    # The caller must then answer without grounding, rather than attach a random FAQ entry.
    assert search("quantum chromodynamics lattice gluon") == []


def test_empty_or_punctuation_only_query_returns_nothing():
    assert search("") == []
    assert search("?!...") == []


def test_top_k_limits_the_number_of_results():
    broad = "bot telegram assistant tasks weather currency language stars payments ai"
    assert len(search(broad, top_k=1)) == 1
    assert len(search(broad, top_k=3)) == 3


def test_cyrillic_queries_are_tokenized():
    assert knowledge_base._tokenize("Привіт, їжак! Ґанок") == {"привіт", "їжак", "ґанок"}


def test_document_ids_are_unique():
    ids = [d.doc_id for d in DOCUMENTS]
    assert len(ids) == len(set(ids))
