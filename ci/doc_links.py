"""Keep checkout links relative on GitHub and absolute on the built site."""

import re


def on_page_markdown(markdown, **kwargs):
    return re.sub(
        r"\]\(\.\./",
        "](https://github.com/vvangelovski/ledgerroom/blob/main/",
        markdown,
    )
