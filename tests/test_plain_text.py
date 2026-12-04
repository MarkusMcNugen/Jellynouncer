"""An overview Jellyfin keeps as HTML, such as a book's description from its .epub file, reaches Discord as plain text;
an overview without tags is left as it is."""
from jellynouncer.config_models import JellyfinConfig
from jellynouncer.jellyfin_api import JellyfinAPI
from jellynouncer.plain_text import plain_text

BOOK_OVERVIEW = ('\t\t\t<p><i>Pride and Prejudice</i> may today be one of <a href="https://example.org/austen">'
                 'Austen&#8217;s</a> best known works.</p>\n\t\t\t<p>Its first line is famous:<br/>'
                 '&ldquo;It is a truth universally acknowledged&hellip;&rdquo;</p>')


def test_paragraphs_line_breaks_and_character_references_become_plain_text():
    assert plain_text(BOOK_OVERVIEW) == (
        "Pride and Prejudice may today be one of Austen’s best known works.\n\n"
        "Its first line is famous:\n“It is a truth universally acknowledged…”")


def test_text_without_tags_and_no_text_are_left_alone():
    assert plain_text("A plain overview with 2 < 3 & a tab\tinside.") == "A plain overview with 2 < 3 & a tab\tinside."
    assert plain_text("") == ""
    assert plain_text(None) is None


async def test_an_item_from_jellyfin_gets_its_overview_as_plain_text():
    api = JellyfinAPI(JellyfinConfig(server_url="http://jellyfin:8096", api_key="0" * 32, user_id="1" * 32))

    item = await api.convert_to_media_item({"Id": "b1", "Name": "Pride and Prejudice", "Type": "Book",
                                            "Overview": BOOK_OVERVIEW})

    assert item.overview.startswith("Pride and Prejudice may today be one of Austen’s best known works.")
    assert "<" not in item.overview
