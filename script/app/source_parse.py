"""Parse existing project code without repeating legacy regex warnings on stderr."""

import ast
import re
import warnings

# Only our synthetic input is filtered. Changing catch_warnings per request would
# race between the scanner and request threads on CPython 3.13.
SOURCE = "<PyNote-source>"


def configure_source_warnings():
    warnings.filterwarnings(
        "ignore",
        message=r".*invalid escape sequence\b",
        category=SyntaxWarning,
        module="^" + re.escape(SOURCE) + "$",
    )


def parse_source(source):
    return ast.parse(source, filename=SOURCE)


def check_source(source):
    compile(source, SOURCE, "exec", dont_inherit=True)
