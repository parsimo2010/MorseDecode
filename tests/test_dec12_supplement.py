"""Prevent re-counting established reads and disagreement by other reader pairs."""

import json
import sqlite3
from copy import deepcopy

from benchmarks.cw.review.dec12.consensus import examine
from benchmarks.cw.review.dec12.coverage import compressed, write_line
from benchmarks.cw.review.dec12.resolve import index_prior
from benchmarks.cw.review.dec12.supplement import extend
from benchmarks.cw.review.dec12.survey import digest
from tests.test_dec12_consensus import paired


def test_neither_word_voting_nor_duplicate_counting(tmp_path):
    trial = examine(*paired(tmp_path))
    blank = dict(agreed=[])
    extra, counts = extend({"ab": trial, "cd": deepcopy(trial)})
    assert not extra and counts["covered"] == 4
    extra, _ = extend({"ab": blank, "bc": deepcopy(trial), "cd": deepcopy(trial)})
    assert len(extra) == 1 and extra[0]["witnesses"] == ["bcd"] * 4
    assert extra[0]["text"] == "Q7 X?"
    broken = deepcopy(trial)
    broken["agreed"][0]["keys"][1]["pattern"] = ".-."
    extra, counts = extend({"ab": blank, "ac": trial, "bd": broken})
    assert counts["conflicting-pairs"] == 2 and len(extra) == 1 and extra[0]["text"] == "X?"


def test_joint_space_conflict_splits_both_pairs(tmp_path):
    trial = examine(*paired(tmp_path))
    second = deepcopy(trial)
    second["agreed"][0]["keys"][1]["space"] = False
    extra, _ = extend({"ab": dict(agreed=[]), "ac": trial, "bd": second})
    assert [g["text"] for g in extra] == ["Q7", "X?"]


def test_only_registered_previous_keys_are_excluded(tmp_path):
    trial = examine(*paired(tmp_path))
    approved = tmp_path / "choices.jsonl.gz"
    with compressed(approved) as dst:
        write_line(
            dst,
            dict(
                id="approved",
                channel=dict(first=48000, tuning=2200, source="test"),
                keys=trial["agreed"][0]["keys"],
            ),
        )
    stamp = digest(approved)
    (tmp_path / "summary.json").write_text(json.dumps(dict(choices=stamp)))
    with sqlite3.connect(":memory:") as db:
        assert index_prior(db, [tmp_path]) == [stamp]
        assert db.execute("SELECT count(*) FROM earlier").fetchone() == (1,)
