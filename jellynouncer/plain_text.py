"""Plain text from the HTML some Jellyfin overviews carry, such as a book's description from its .epub file, for
Discord, which shows text and markdown but not HTML."""
import re
from html.parser import HTMLParser
from typing import List, Optional

# Tags whose end closes a paragraph, and tags that start a new line
PARAGRAPH_TAGS = {"p", "div", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol"}
LINE_TAGS = {"br", "li"}
# An opening, closing or self-closing tag, or a comment; a lone < in text is none of these
TAG = re.compile(r"<[A-Za-z!/][^>]*>")


class _TextCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in LINE_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in PARAGRAPH_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(markup: Optional[str]) -> Optional[str]:
    """markup without its HTML tags: a closed paragraph becomes a blank line, a line break or list item a new line,
    and a character reference the character it stands for. Text with no tag, and None, come back unchanged."""
    if not markup or not TAG.search(markup):
        return markup
    collector = _TextCollector()
    collector.feed(markup)
    collector.close()
    text = re.sub(r"[ \t]+", " ", "".join(collector.parts))
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
