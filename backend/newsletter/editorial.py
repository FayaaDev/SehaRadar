"""Editable weekly copy conventions. Call on plain text, never HTML or URLs.

Unlabelled numbers are ambiguous: only explicit quantity units trigger grouping.
Year ranges use Unicode LTR isolates; callers must retain them when rendering RTL.
"""

import json
from pathlib import Path
import re

__all__ = ["load_dictionaries", "standardize_text"]


def load_dictionaries() -> dict:
    """Read fresh copies; callers freeze this JSON-compatible result per issue."""
    root = Path(__file__).parent
    dictionaries = {name: json.loads((root / f"editorial-{name}.json").read_text(encoding="utf-8"))
                    for name in ("medical", "numbers")}
    terms, numbers = dictionaries["medical"]["terms"], dictionaries["numbers"]
    if (not isinstance(terms, dict)
            or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in terms.items())
            or numbers["digits"] != "0123456789" or numbers["thousands_separator"] != ","
            or any(not isinstance(numbers[key], list) or not numbers[key]
                   or any(not isinstance(item, str) or not item for item in numbers[key])
                   for key in ("rules", "quantity_units", "identifier_labels"))):
        raise ValueError("Invalid weekly editorial dictionaries")
    return dictionaries


def standardize_text(value: str, dictionaries=None) -> str:
    """Expand exact terms and format explicit quantities without guessing numeric meaning."""
    dictionaries = load_dictionaries() if dictionaries is None else dictionaries
    if not dictionaries:  # Legacy frozen issues have no editorial conventions.
        return value
    terms, numbers = dictionaries["medical"]["terms"], dictionaries["numbers"]
    if terms:
        pattern = "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True))
        value = re.sub(r"(?<![\w-])(?:" + pattern + r")(?![\w-])", lambda m: terms[m[0]], value)
    value = value.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", numbers["digits"] * 2))
    labels = "|".join(re.escape(label) for label in numbers["identifier_labels"])

    def identifier_before(position):
        return re.search(r"(?<!\w)(?:" + labels + r")[\s:#№]*$", value[:position], re.IGNORECASE)

    def year_range(match):
        if identifier_before(match.start()):
            return match[0]
        first, last = sorted((match[1], match[2]))
        return "\u2066" + first + "-" + last + "\u2069"

    value = re.sub(r"(?<![\w./:\-–\u2066])((?:19|20)[0-9]{2})[ \t]*[-–][ \t]*"
                   r"((?:19|20)[0-9]{2})(?![\w./:\-–\u2069])", year_range, value)
    units = "|".join(re.escape(unit) for unit in sorted(numbers["quantity_units"], key=len, reverse=True))

    def quantity(match):
        if (identifier_before(match.start())
                or re.search(r"(?:[0-9][ \t]*[/.:–-]|[+-])[ \t]*$", value[:match.start()])):
            return match[0]
        digits = re.sub(r"[ ,٬\u00a0\u202f]", "", match[0])
        if digits.startswith("0"):  # Leading zeros may carry identifier/precision information.
            return match[0]
        return format(int(digits), ",").replace(",", numbers["thousands_separator"])

    # Do not match a suffix of a decimal, date, signed value, range or identifier.
    return re.sub(r"(?<![\w.,٫٬/+:\-–%٪])(?:[0-9]{1,3}(?:[ ,٬\u00a0\u202f][0-9]{3})+|[0-9]+)"
                  r"(?=[ \t\u00a0\u202f]+(?:" + units + r")(?!\w))", quantity, value)
