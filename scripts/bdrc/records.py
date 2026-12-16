"""Reader for EasyEDA Pro line-record streams (.esch2 / .epcb2 / .epan2).

Each non-empty line holds a JSON record followed by optional attributes:
``{record}||{attrs}|`` or ``{record}|||`` when a record carries no attributes.
A ``DOCHEAD`` record opens a new document inside the same file.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


class RecordError(ValueError):
    """Raised when a record line cannot be decoded."""


@dataclass
class Item:
    line: int
    record: dict
    attrs: dict


@dataclass
class Document:
    header: dict
    items: list = field(default_factory=list)

    @property
    def doc_type(self) -> str:
        return str(self.header.get("docType") or "")

    @property
    def uuid(self) -> str:
        return str(self.header.get("uuid") or "")


_DECODER = json.JSONDecoder()


def iter_records(text: str):
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        try:
            record, end = _DECODER.raw_decode(line)
        except json.JSONDecodeError as exc:
            raise RecordError(f"line {lineno}: record is not valid JSON ({exc.msg})") from exc
        if not isinstance(record, dict):
            raise RecordError(f"line {lineno}: record is not a JSON object")
        rest = line[end:]
        attrs = {}
        if rest.startswith("||"):
            payload = rest[2:].strip()
            if payload.endswith("|"):
                payload = payload[:-1]
            if payload:
                try:
                    attrs = json.loads(payload)
                except json.JSONDecodeError as exc:
                    raise RecordError(
                        f"line {lineno}: attributes are not valid JSON ({exc.msg})"
                    ) from exc
                if not isinstance(attrs, dict):
                    raise RecordError(f"line {lineno}: attributes are not a JSON object")
        elif rest.strip():
            raise RecordError(f"line {lineno}: unexpected trailing text after record")
        yield Item(line=lineno, record=record, attrs=attrs)


def read_documents(path: Path) -> list:
    """Split a record stream into documents keyed by DOCHEAD records."""
    docs = []
    current = None
    for item in iter_records(Path(path).read_text(encoding="utf-8")):
        if item.record.get("type") == "DOCHEAD":
            current = Document(header=dict(item.attrs))
            docs.append(current)
        elif current is not None:
            current.items.append(item)
    return docs
