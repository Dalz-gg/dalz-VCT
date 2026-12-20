from cogs.apex_recruitment import join_error, recruitment_state


def test_recruitment_state_open_full_and_closed():
    assert recruitment_state(1) == "open"
    assert recruitment_state(2) == "open"
    assert recruitment_state(3) == "full"
    assert recruitment_state(3, closed=True) == "closed"


def test_join_error_prevents_duplicate_full_and_closed_join():
    assert join_error(["10"], "10", "open") == "すでに参加しています。"
    assert join_error(["10", "11", "12"], "13", "full") == "募集は満員です。"
    assert join_error(["10"], "11", "closed") == "募集は終了しています。"
    assert join_error(["10"], "11", "open") is None
