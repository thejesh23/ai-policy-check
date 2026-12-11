from aipolicy.trailers import parse


def keys(msg):
    return [(t.key, t.value) for t in parse(msg).trailers]


def test_trailer_block_is_last_paragraph():
    msg = "fix: thing\n\nLonger body.\n\nAssisted-by: Claude Code (claude-opus-4-5)\nSigned-off-by: A <a@x>\n"
    assert keys(msg) == [("Assisted-by", "Claude Code (claude-opus-4-5)"), ("Signed-off-by", "A <a@x>")]
    assert parse(msg).subject == "fix: thing"


def test_subject_alone_is_never_trailers():
    assert keys("Assisted-by: Claude Code (x-1)") == []


def test_body_paragraph_with_prose_is_not_a_trailer_block():
    assert keys("subj\n\nSee: the docs for more.\nThis line is prose.\n") == []


def test_continuation_lines_join_the_value():
    msg = "subj\n\nAssisted-by: Claude Code\n (claude-opus-4-5)\n"
    assert keys(msg) == [("Assisted-by", "Claude Code (claude-opus-4-5)")]


def test_git_generated_trailer_allows_some_prose():
    msg = "subj\n\nSigned-off-by: A <a@x>\nAssisted-by: Tool (m-1)\n[fixed typo]\n"
    assert [k for k, _ in keys(msg)] == ["Signed-off-by", "Assisted-by"]


def test_comments_and_scissors_are_dropped_for_hooks():
    text = ("subj\n\nAssisted-by: Tool (m-1)\n# Please enter the commit message\n"
            "# ------------------------ >8 ------------------------\ndiff --git a b\n")
    msg = parse(text, strip_comments=True)
    assert [(t.key, t.value) for t in msg.trailers] == [("Assisted-by", "Tool (m-1)")]


def test_crlf_and_empty():
    assert keys("subj\r\n\r\nAssisted-by: T (m1)\r\n") == [("Assisted-by", "T (m1)")]
    assert parse("").subject == ""


def test_key_match_is_case_insensitive():
    t = parse("s\n\nco-authored-by: X <x@y>").trailers[0]
    assert t.is_("Co-Authored-By") and t.is_("co-authored-by:")
