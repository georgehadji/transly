"""Tests for verse-per-line corpus alignment."""

from services.worker.corpus.align_vpl import align, load


def _write(tmp_path, name, lines):
    path = tmp_path / name
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def test_load_parses_reference_and_text(tmp_path):
    path = _write(
        tmp_path,
        "src.txt",
        [
            "GEN 1:1 In the beginning, God created the heavens and the earth.",
            "JHN 3:16 For God so loved the world.",
        ],
    )
    verses = load(path)
    assert verses["GEN 1:1"].startswith("In the beginning")
    assert verses["JHN 3:16"] == "For God so loved the world."


def test_load_skips_placeholder_and_malformed_lines(tmp_path):
    path = _write(
        tmp_path,
        "src.txt",
        [
            "GEN 1:1 A verse long enough to survive the filter.",
            "GEN 1:2 -",
            "this line is not a verse at all",
        ],
    )
    verses = load(path)
    assert set(verses) == {"GEN 1:1"}


def test_align_joins_on_reference_only(tmp_path):
    """The join is by reference, never by position: a target missing a verse
    must not shift every later pairing by one."""
    source = load(
        _write(
            tmp_path,
            "s.txt",
            [
                "GEN 1:1 In the beginning God created the heavens.",
                "GEN 1:2 The earth was formless and empty and dark.",
                "GEN 1:3 God said let there be light and there was light.",
            ],
        )
    )
    target = load(
        _write(
            tmp_path,
            "t.txt",
            [
                "GEN 1:1 En el principio crio Dios los cielos.",
                # 1:2 absent from this edition.
                "GEN 1:3 Y dijo Dios sea la luz y fue la luz.",
            ],
        )
    )

    pairs = align(source, target)

    assert [p["ref"] for p in pairs] == ["GEN 1:1", "GEN 1:3"]
    assert pairs[1]["target_text"].startswith("Y dijo Dios")


def test_align_drops_verses_below_min_chars(tmp_path):
    source = load(
        _write(
            tmp_path,
            "s.txt",
            [
                "JHN 11:35 Jesus wept.",
                "JHN 3:16 For God so loved the world that he gave his Son.",
            ],
        )
    )
    target = load(
        _write(
            tmp_path,
            "t.txt",
            [
                "JHN 11:35 Jesus lloro.",
                "JHN 3:16 Porque de tal manera amo Dios al mundo que dio a su Hijo.",
            ],
        )
    )

    refs = [p["ref"] for p in align(source, target, min_chars=15)]
    assert refs == ["JHN 3:16"], "the two-word verse should be filtered out"
