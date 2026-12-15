"""Deterministic encoding detection, BOM stripping, and line-ending normalization."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

from fileconv_mcp.models import ParseError, ValidationError

_BOM_TABLE: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF32_LE, "utf-32-le"),
    (codecs.BOM_UTF32_BE, "utf-32-be"),
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)


@dataclass(frozen=True)
class DecodedText:
    """Result of decoding raw file bytes into normalized text."""

    text: str
    encoding: str
    had_bom: bool
    line_ending: str


def detect_line_ending(text: str) -> str:
    """Classify dominant line endings in decoded text before normalization."""
    crlf = text.count("\r\n")
    without_crlf = text.replace("\r\n", "")
    lf = without_crlf.count("\n")
    cr = without_crlf.count("\r")

    present = [name for name, count in (("crlf", crlf), ("lf", lf), ("cr", cr)) if count > 0]
    if not present:
        return "none"
    if len(present) > 1:
        return "mixed"
    return present[0]


def normalize_line_endings(text: str) -> str:
    """Normalize CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def detect_and_decode(raw: bytes, preferred_encoding: str | None = None) -> DecodedText:
    """Decode bytes with BOM stripping and fallback encoding detection."""
    had_bom = False
    detected_encoding: str | None = None
    payload = raw

    if preferred_encoding:
        try:
            codecs.lookup(preferred_encoding)
        except LookupError as exc:
            raise ValidationError(f"Unknown encoding: '{preferred_encoding}'") from exc
        norm_pref = preferred_encoding.lower().replace("_", "-")
        for bom, bom_enc in _BOM_TABLE:
            if raw.startswith(bom) and norm_pref in {bom_enc, "utf-8-sig", "utf-16", "utf-32"}:
                had_bom = True
                payload = raw[len(bom) :]
                break
        try:
            decoded = payload.decode(preferred_encoding)
        except UnicodeDecodeError as exc:
            raise ParseError(
                f"Failed to decode input with encoding '{preferred_encoding}': {exc}"
            ) from exc
        detected_encoding = "utf-8" if norm_pref == "utf-8-sig" else norm_pref
    else:
        for bom, bom_enc in _BOM_TABLE:
            if raw.startswith(bom):
                had_bom = True
                detected_encoding = bom_enc
                payload = raw[len(bom) :]
                break

        if detected_encoding is not None:
            try:
                decoded = payload.decode(detected_encoding)
            except UnicodeDecodeError as exc:
                raise ParseError(
                    f"Failed to decode BOM-marked '{detected_encoding}' input: {exc}"
                ) from exc
        else:
            decoded = ""
            for candidate in ("utf-8", "cp1252", "latin-1"):
                try:
                    decoded = payload.decode(candidate)
                    detected_encoding = candidate
                    break
                except UnicodeDecodeError:
                    continue
            if detected_encoding is None:
                raise ParseError("Unable to decode input bytes with supported encodings.")

    if decoded.startswith("\ufeff"):
        had_bom = True
        decoded = decoded[1:]

    line_ending = detect_line_ending(decoded)
    normalized = normalize_line_endings(decoded)
    return DecodedText(
        text=normalized,
        encoding=detected_encoding,
        had_bom=had_bom,
        line_ending=line_ending,
    )


def encode_text(text: str, encoding: str = "utf-8", line_ending: str = "\n") -> bytes:
    """Encode normalized LF text to target encoding and line endings."""
    try:
        codecs.lookup(encoding)
    except LookupError as exc:
        raise ValidationError(f"Unknown output encoding: '{encoding}'") from exc

    if line_ending != "\n":
        text = normalize_line_endings(text).replace("\n", line_ending)
    try:
        return text.encode(encoding)
    except UnicodeEncodeError as exc:
        raise ValidationError(f"Text cannot be encoded using '{encoding}': {exc}") from exc
