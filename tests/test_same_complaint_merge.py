"""The owner's rule for a list asked again (``step_5_same_complaint.release.merged_groups``): the
earlier groups stay, a new answer counts only through the claims new to the list. Plain data."""

from __future__ import annotations

from typing import Any

import pytest

from step_5_same_complaint.release import groups_problem, merged_groups

EARLIER_LIST = ["a", "b", "c", "d", "e", "f"]


def groups(*members: tuple[str, str]) -> list[dict[str, Any]]:
    """``[{"label", "claims"}]`` from ``("label", "claim claim ...")`` pairs."""

    return [{"label": label, "claims": claims.split()} for label, claims in members]


def merge(earlier: list[dict[str, Any]], answer: list[dict[str, Any]], today: list[str],
          earlier_list: list[str] = EARLIER_LIST) -> list[dict[str, Any]]:
    merged = merged_groups(earlier, earlier_list, answer, today)
    assert groups_problem(merged, today) is None
    return merged


def test_an_earlier_group_the_new_answer_dropped_stays() -> None:
    earlier = groups(("deposit", "a b"))
    answer = groups(("slow", "c n"))
    assert merge(earlier, answer, [*EARLIER_LIST, "n"]) == groups(("deposit", "a b"), ("slow", "c n"))


def test_a_new_claim_joins_an_earlier_group() -> None:
    earlier = groups(("deposit", "a b"))
    answer = groups(("kept the money", "n a b"))
    assert merge(earlier, answer, ["a", "n", "b", "c"]) == groups(("deposit", "a n b"))


def test_a_new_claim_paired_with_a_lone_older_claim_makes_a_new_group() -> None:
    earlier = groups(("deposit", "a b"))
    answer = groups(("slow", "n c"))
    assert merge(earlier, answer, [*EARLIER_LIST, "n"]) == groups(("deposit", "a b"), ("slow", "c n"))


def test_a_new_claim_alone_with_new_claims_makes_a_new_group() -> None:
    answer = groups(("rude", "m n"))
    assert merge([], answer, [*EARLIER_LIST, "m", "n"]) == groups(("rude", "m n"))


def test_a_new_claim_touching_two_earlier_groups_joins_the_one_it_shares_more_with() -> None:
    earlier = groups(("deposit", "a b"), ("slow", "c d e"))
    answer = groups(("bad agency", "a c d f n"))  # shares 1 with deposit, 2 with slow
    merged = merge(earlier, answer, [*EARLIER_LIST, "n"])
    # slow gains the new claim and "f" (in no earlier group); deposit is untouched; the two
    # earlier groups are not merged
    assert merged == groups(("deposit", "a b"), ("slow", "c d e f n"))


def test_on_a_tie_the_first_earlier_group_wins() -> None:
    earlier = groups(("deposit", "a b"), ("slow", "c d"))
    answer = groups(("bad agency", "a c n"))
    assert merge(earlier, answer, [*EARLIER_LIST, "n"]) == groups(("deposit", "a b n"),
                                                                  ("slow", "c d"))


def test_a_group_of_older_claims_only_is_ignored() -> None:
    earlier = groups(("deposit", "a b"))
    answer = groups(("slow", "c d"), ("deposit again", "a e"))
    assert merge(earlier, answer, EARLIER_LIST) == earlier


def test_an_earlier_group_that_lost_a_claim_shrinks_and_is_dropped_at_one() -> None:
    earlier = groups(("deposit", "a b c"), ("slow", "d e"))
    today = ["a", "c", "d", "f"]  # b and e left the list
    assert merge(earlier, [], today) == groups(("deposit", "a c"))


def test_an_earlier_group_left_with_one_claim_is_kept_by_a_new_claim() -> None:
    earlier = groups(("deposit", "a b"))
    answer = groups(("money", "a n"))
    assert merge(earlier, answer, ["a", "c", "n"]) == groups(("deposit", "a n"))


def test_order_earlier_groups_first_then_new_ones_in_the_answer_order() -> None:
    earlier = groups(("slow", "d e"), ("deposit", "a b"))
    answer = groups(("rude", "n f"), ("far", "m c"), ("deposit too", "b o"))
    today = ["o", "a", "b", "c", "d", "e", "f", "m", "n"]
    assert merge(earlier, answer, today) == groups(
        ("slow", "d e"), ("deposit", "o a b"), ("rude", "f n"), ("far", "c m"))


@pytest.mark.parametrize("earlier, answer, what", [
    (groups(("x", "a z")), [], "earlier"),  # z was not in the earlier list
    ([], groups(("x", "a n"), ("y", "n b")), "new"),  # n in two groups
    ([], groups(("x", "n")), "new"),
])
def test_groups_that_do_not_fit_their_list_raise(earlier: list[dict[str, Any]],
                                                answer: list[dict[str, Any]], what: str) -> None:
    with pytest.raises(ValueError, match=f"The {what} same-complaint groups do not fit"):
        merged_groups(earlier, EARLIER_LIST, answer, [*EARLIER_LIST, "n"])
