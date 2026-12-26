import pytest

from fathom.core.blocks import replace_block

S, E = "<!-- graph:start -->", "<!-- graph:end -->"


def test_replace_block_preserves_outside_bytes():
    pre = "head  \r\nline two \r\n"
    post = "\r\ntail \r\n"
    text = f"{pre}{S}\nold\n{E}{post}"
    out = replace_block(text, "graph", "new\nstuff")
    assert out == f"{pre}{S}\nnew\nstuff\n{E}{post}"
    assert out.startswith(pre) and out.endswith(post)


def test_replace_block_appends_with_heading_when_missing():
    out = replace_block("body\n", "graph", "c", heading="## Graph")
    assert out == f"body\n\n## Graph\n\n{S}\nc\n{E}\n"
    assert replace_block("body", "graph", "c") == f"body\n{S}\nc\n{E}\n"


def test_replace_block_rejects_duplicate_markers():
    with pytest.raises(ValueError):
        replace_block(f"{S}\na\n{E}\n{S}\nb\n{E}", "graph", "x")
    with pytest.raises(ValueError):
        replace_block(f"{E}\n{S}\n", "graph", "x")


def test_replace_block_inserts_under_existing_heading():
    text = "# A\n\n## Graph\n\nHand body.\n\n## Next\n"
    out = replace_block(text, "graph", "c", heading="## Graph")
    assert out == f"# A\n\n## Graph\n\n{S}\nc\n{E}\n\nHand body.\n\n## Next\n"
    assert out.count("## Graph") == 1
    again = replace_block(out, "graph", "d", heading="## Graph")
    assert again == out.replace("\nc\n", "\nd\n")


def test_replace_block_heading_absent_appends():
    out = replace_block("# A\n\n## Other\n", "graph", "c", heading="## Graph")
    assert out == f"# A\n\n## Other\n\n## Graph\n\n{S}\nc\n{E}\n"


def test_replace_block_uses_first_heading_and_skips_fences():
    text = "```\n## Graph\n```\n## Graph\nx\n## Graph\ny\n"
    out = replace_block(text, "graph", "c", heading="## Graph")
    assert out == f"```\n## Graph\n```\n## Graph\n\n{S}\nc\n{E}\nx\n## Graph\ny\n"


def test_block_error_reports_malformed_markers_only():
    from fathom.core.blocks import block_error

    assert block_error("no block here", "graph") is None
    assert block_error(f"{S}\nx\n{E}", "graph") is None
    assert block_error(f"{S}\nx\n", "graph")
    assert block_error(f"{E}\nx\n{S}", "graph")
    assert block_error(f"{S}{S}{E}", "graph")


def test_strip_blocks_and_has_block():
    from fathom.core.blocks import has_block, strip_blocks

    text = (
        f"intro [[a]]\n{S}\n[[b]]\n{E}\nmid\n"
        "<!-- scope:start -->\n[[c]]\n<!-- scope:end -->\nend [[d]]\n"
    )
    assert strip_blocks(text) == "intro [[a]]\n\nmid\n\nend [[d]]\n"
    assert has_block(text, "graph") and has_block(text, "scope")
    assert not has_block(text, "profile")
    # an unmatched start marker is left alone
    assert strip_blocks(f"x\n{S}\n[[b]]\n") == f"x\n{S}\n[[b]]\n"


def test_heading_last_line_without_newline_is_not_duplicated():
    text = "# P\n\n## Network diagram"
    out = replace_block(text, "graph", "X", heading="## Network diagram")
    assert out.count("## Network diagram") == 1
    assert (
        out
        == "# P\n\n## Network diagram\n\n<!-- graph:start -->\nX\n<!-- graph:end -->\n"
    )
    # a second refresh changes nothing
    assert replace_block(out, "graph", "X", heading="## Network diagram") == out
