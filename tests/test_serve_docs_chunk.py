"""Tests for chunking the Serve docs pages (kb/serve_docs/chunk.py), one test per rule."""

from kb.serve_docs.chunk import (
    MAX_CHARS,
    MIN_CHARS,
    Section,
    chunk_page,
    clean,
    merge_small,
    slugify,
    split_by_headings,
    split_faq,
    split_long,
)

PAGE_URL = "https://serve.scilifelab.se/docs/shiny/"
BREADCRUMB = ["Application hosting", "Shiny app hosting"]


def long_paragraph(char, length):
    """A paragraph of the given length: one word of char repeated."""
    return char * length


# ------------------------------- Rule 1: clean -------------------------------

def test_clean_drops_macros_and_images_and_converts_links():
    md = (
        "Intro\n"
        "[image:5 size:large]\n"
        '<img src="a.png">\n'
        'See <a href="https://example.org">the guide</a>.\n'
        '<a href="https://example.org/empty"></a>\n'
        "\n\n\n\nEnd   "
    )
    assert clean(md) == "Intro\n\nSee [the guide](https://example.org).\n\nEnd"


# ------------------------- Rule 2: split by headings -------------------------

def test_split_by_headings_keeps_heading_path():
    md = "Intro\n## Guide\nText A\n### Step 1\nText B\n## Other\nText C"
    sections = split_by_headings(md)

    paths = []
    for section in sections:
        paths.append((section.headings, section.text))
    assert paths == [
        ([], "Intro"),
        (["Guide"], "Text A"),
        (["Guide", "Step 1"], "Text B"),
        (["Other"], "Text C"),
    ]


def test_split_by_headings_ignores_comments_in_code_blocks():
    md = "## Setup\n```bash\n# install it\npip install x\n```"
    sections = split_by_headings(md)
    assert len(sections) == 1
    assert sections[0].headings == ["Setup"]
    assert "# install it" in sections[0].text


def test_split_by_headings_removes_bold_from_titles():
    sections = split_by_headings("## **Step 1.** Create an app\nText")
    assert sections[0].headings == ["Step 1. Create an app"]


# ----------------------------- Rule 3: FAQ items -----------------------------

def test_split_faq_one_item_per_bold_question():
    faq = Section(["FAQ"], 2, "Some intro\n**Can I use R?**\nYes.\n**Is it free?**\nYes, it is.")
    items = split_faq([faq])

    found = []
    for item in items:
        found.append((item.headings, item.text, item.faq))
    assert found == [
        (["FAQ"], "Some intro", False),
        (["FAQ", "Can I use R?"], "Yes.", True),
        (["FAQ", "Is it free?"], "Yes, it is.", True),
    ]


def test_split_faq_marks_heading_under_faq_heading():
    question = Section(["Frequently asked questions", "Can I use R?"], 3, "Yes.")
    items = split_faq([question])
    assert items[0].faq is True


# ------------------------- Rule 4: merge small ones --------------------------

def test_merge_small_merges_short_section_into_next():
    short = Section(["A"], 2, "short")
    other = Section(["B"], 2, long_paragraph("b", MIN_CHARS))
    merged = merge_small([short, other])
    assert len(merged) == 1
    assert merged[0].headings == ["A"]
    assert merged[0].text == "short\n\n## B\n\n" + other.text


def test_merge_small_never_merges_faq_items():
    first = Section(["FAQ", "Q1"], 2, "Yes.", faq=True)
    second = Section(["FAQ", "Q2"], 2, "No.", faq=True)
    merged = merge_small([first, second])
    assert len(merged) == 2


def test_merge_small_keeps_result_under_max_chars():
    short = Section(["A"], 2, "short")
    big = Section(["B"], 2, long_paragraph("b", MAX_CHARS))
    merged = merge_small([short, big])
    assert len(merged) == 2


# -------------------------- Rule 5: split long ones --------------------------

def test_split_long_keeps_short_text_whole():
    assert split_long("short text") == ["short text"]


def test_split_long_splits_between_paragraphs():
    first = long_paragraph("a", 2000)
    second = long_paragraph("b", 2000)
    parts = split_long(first + "\n\n" + second)
    assert parts == [first, second]


def test_split_long_never_cuts_a_code_block():
    code = "```\n" + "line\n\n" * 1000 + "```"
    parts = split_long("Intro text\n\n" + code)
    assert parts == ["Intro text", code]


def test_split_long_keeps_lead_in_with_what_it_introduces():
    first = long_paragraph("a", 2000)
    lead_in = "Insert the code below:"
    second = long_paragraph("b", 2000)
    parts = split_long(first + "\n\n" + lead_in + "\n\n" + second)
    assert parts == [first, lead_in + "\n\n" + second]


# --------------------- Rule 6: context header and links ----------------------

def test_slugify():
    assert slugify("Step 2. Create an app!") == "step-2-create-an-app"


def test_chunk_page_adds_header_link_and_stable_ids():
    body = long_paragraph("x", MIN_CHARS)
    page = {
        "url": PAGE_URL,
        "breadcrumb": BREADCRUMB,
        "markdown": "## Step 1. Build\n" + body,
    }
    chunks = chunk_page(page)
    assert len(chunks) == 1

    chunk = chunks[0]
    assert chunk["source"] == "serve_docs"
    assert chunk["page_title"] == "Shiny app hosting"
    assert chunk["text"] == "Application hosting > Shiny app hosting > Step 1. Build\n\n" + body
    assert chunk["content"] == body
    assert chunk["section_url"] == PAGE_URL + "#wiki-toc-step-1-build"
    assert chunk["part"] is None
    assert chunk["chunk_index"] == 0
    # Same page, same position: same id
    assert chunk["id"] == chunk_page(page)[0]["id"]


def test_chunk_page_faq_item_links_to_faq_heading():
    page = {
        "url": PAGE_URL,
        "breadcrumb": BREADCRUMB,
        "markdown": "## FAQ\n**Can I use R?**\nYes.",
    }
    chunks = chunk_page(page)
    assert len(chunks) == 1
    assert chunks[0]["type"] == "faq"
    assert chunks[0]["headings"] == ["FAQ", "Can I use R?"]
    assert chunks[0]["section_url"] == PAGE_URL + "#wiki-toc-faq"


def test_chunk_page_numbers_parts_of_a_split_section():
    first = long_paragraph("a", 2000)
    second = long_paragraph("b", 2000)
    page = {
        "url": PAGE_URL,
        "breadcrumb": BREADCRUMB,
        "markdown": "## Long\n" + first + "\n\n" + second,
    }
    chunks = chunk_page(page)

    parts = []
    for chunk in chunks:
        parts.append(chunk["part"])
    assert parts == [0, 1]
