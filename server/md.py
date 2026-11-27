import re

from markdown import Markdown
import nh3


_HTML_CLEANER = nh3.Cleaner(
    tags=nh3.ALLOWED_TAGS | {"section", "aside"},
    attributes={
        **nh3.ALLOWED_ATTRIBUTES,
        "*": {"id", "title"},
        "a": {"href", "title"},
        "code": {"class"},
        "img": {"src", "alt", "title", "width", "height"},
    },
    allowed_classes={
        "div": {"footnote"},
        "a": {"footnote-ref", "footnote-backref"},
    },
    attribute_filter=lambda tag, attr, value: (
        " ".join(name for name in value.split() if re.fullmatch(r"language-[\w+-]+", name))
        if tag == "code" and attr == "class" else value
    ),
    url_schemes={"http", "https", "mailto"},
)


def render(text: str) -> str:
    markdown = Markdown(
        extensions=["footnotes", "fenced_code", "tables", "toc"],
        extension_configs={"toc": {"baselevel": 2}},
    )
    return sanitize(markdown.convert(text))


def sanitize(html: str) -> str:
    return _HTML_CLEANER.clean(html)
