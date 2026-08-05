"""Unit tests for the judge-parsing logic in run_quality.

_score_batch itself makes no network call - it only parses a response object
it is handed - so it is testable without the network/token dependency that
keeps the rest of run_quality out of the normal suite.
"""

from unittest.mock import MagicMock

from services.worker.evals.run_quality import _score_batch


def _client_returning(text: str) -> MagicMock:
    client = MagicMock()
    client.translate.return_value = MagicMock(text=text)
    return client


def test_score_batch_parses_a_well_formed_judge_reply():
    client = _client_returning(
        '[{"candidate": "A", "adequacy": 5, "fluency": 4}, '
        '{"candidate": "B", "adequacy": 3, "fluency": 3}]'
    )
    scores = _score_batch(client, "judge-model", "source", "en", ["cand a", "cand b"])
    assert scores == [(5.0, 4.0), (3.0, 3.0)]


def test_score_batch_returns_none_for_a_row_missing_a_field_instead_of_raising():
    """The bug this guards: a judge reply missing 'adequacy' for one candidate
    used to raise KeyError out of _score_batch, which killed an entire
    ThreadPoolExecutor run - on a 50-case run this discarded the ~20 cases
    still in flight along with the network spend already paid for them."""
    client = _client_returning(
        '[{"candidate": "A", "fluency": 4}, '
        '{"candidate": "B", "adequacy": 3, "fluency": 3}]'
    )
    scores = _score_batch(client, "judge-model", "source", "en", ["cand a", "cand b"])
    assert scores == [None, (3.0, 3.0)]


def test_score_batch_returns_none_for_every_candidate_on_non_json_reply():
    client = _client_returning("the judge did not reply in JSON")
    scores = _score_batch(client, "judge-model", "source", "en", ["cand a", "cand b"])
    assert scores == [None, None]


def test_score_batch_ignores_a_row_naming_an_unknown_candidate_letter():
    client = _client_returning(
        '[{"candidate": "A", "adequacy": 5, "fluency": 4}, '
        '{"candidate": "Z", "adequacy": 1, "fluency": 1}]'
    )
    scores = _score_batch(client, "judge-model", "source", "en", ["cand a", "cand b"])
    assert scores == [(5.0, 4.0), None]
