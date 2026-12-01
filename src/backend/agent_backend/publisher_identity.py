"""Conservative matching of Authenticode signer identity to manifest Publisher."""

from __future__ import annotations

import re
import unicodedata

_ATTRIBUTE_NAMES = {
    "2.5.4.3": "CN",
    "2.5.4.10": "O",
    "CN": "CN",
    "COMMONNAME": "CN",
    "O": "O",
    "ORGANIZATIONNAME": "O",
    "OID.2.5.4.3": "CN",
    "OID.2.5.4.10": "O",
}
_LEGAL_SUFFIX_ALIASES = {
    "incorporated": "inc",
    "corporation": "corp",
    "limited": "ltd",
    "company": "co",
}


def publisher_matches_signer(publisher: str, subject: str) -> bool:
    """Match manifest Publisher to the signer's O, or CN only when O is absent.

    A present but conflicting Organization is authoritative and is never
    bypassed by a matching Common Name. Ambiguous or malformed subjects fail
    closed.
    """
    if not isinstance(publisher, str) or not publisher.strip():
        return False
    attributes = _subject_attributes(subject)
    if attributes is None:
        return False
    organizations = attributes.get("O", [])
    if organizations:
        if len(organizations) != 1:
            return False
        signer_name = organizations[0]
    else:
        common_names = attributes.get("CN", [])
        if len(common_names) != 1:
            return False
        signer_name = common_names[0]
    expected = _normalize_identity(publisher)
    observed = _normalize_identity(signer_name)
    return bool(expected and observed and expected == observed)


def _subject_attributes(subject: str) -> dict[str, list[str]] | None:
    if not isinstance(subject, str) or not subject or len(subject) > 1000:
        return None
    result: dict[str, list[str]] = {"O": [], "CN": []}
    for rdn in _split_escaped(subject, {",", ";"}):
        for component in _split_escaped(rdn, {"+"}):
            pair = _split_first_unescaped(component, "=")
            if pair is None:
                return None
            raw_key, raw_value = pair
            key = _ATTRIBUTE_NAMES.get(raw_key.strip().upper())
            if key is None:
                continue
            value = _unescape_value(raw_value.strip())
            if value is None or not value.strip():
                return None
            result[key].append(value)
    return result


def _split_escaped(value: str, delimiters: set[str]) -> list[str]:
    pieces: list[str] = []
    current: list[str] = []
    escaped = False
    quoted = False
    for character in value:
        if escaped:
            current.extend(("\\", character))
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            current.append(character)
            quoted = not quoted
        elif character in delimiters and not quoted:
            pieces.append("".join(current))
            current.clear()
        else:
            current.append(character)
    if escaped or quoted:
        return []
    pieces.append("".join(current))
    return pieces


def _split_first_unescaped(value: str, delimiter: str) -> tuple[str, str] | None:
    escaped = False
    quoted = False
    for index, character in enumerate(value):
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            quoted = not quoted
        elif character == delimiter and not quoted:
            return value[:index], value[index + 1:]
    return None


def _unescape_value(value: str) -> str | None:
    if value.startswith('"') or value.endswith('"'):
        if len(value) < 2 or not (value.startswith('"') and value.endswith('"')):
            return None
        value = value[1:-1]
    output: list[str] = []
    index = 0
    while index < len(value):
        if value[index] != "\\":
            if value[index] == '"':
                return None
            output.append(value[index])
            index += 1
            continue
        if index + 1 >= len(value):
            return None
        if (
            index + 2 < len(value)
            and re.fullmatch(r"[0-9A-Fa-f]{2}", value[index + 1:index + 3])
        ):
            encoded = bytearray()
            while (
                index + 2 < len(value)
                and value[index] == "\\"
                and re.fullmatch(r"[0-9A-Fa-f]{2}", value[index + 1:index + 3])
            ):
                encoded.append(int(value[index + 1:index + 3], 16))
                index += 3
            try:
                output.append(encoded.decode("utf-8"))
            except UnicodeDecodeError:
                return None
            continue
        output.append(value[index + 1])
        index += 2
    decoded = "".join(output)
    if any(ord(character) < 0x20 for character in decoded):
        return None
    return decoded


def _normalize_identity(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    # Legal suffix abbreviations may contain periods in X.500 display names.
    normalized = re.sub(r"\bl\s*\.\s*l\s*\.\s*c\s*\.?(?=\s|$)", " llc", normalized)
    normalized = re.sub(r"\bl\s*\.\s*t\s*\.\s*d\s*\.?(?=\s|$)", " ltd", normalized)
    tokens = re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)
    if not tokens:
        return ""
    tokens = [_LEGAL_SUFFIX_ALIASES.get(token, token) for token in tokens]
    return " ".join(tokens)
