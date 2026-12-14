"""Resultados normalizados.

Faqture responde comprobantes y guías con un sobre `{success, data, links, response}`
y anulaciones con el objeto de anulación. Aquí se traducen a tipos estables con un
`Outcome` que el sistema integrador puede mapear a sus propios estados.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class Outcome(str, Enum):
    ACCEPTED = "ACCEPTED"
    ACCEPTED_WITH_NOTES = "ACCEPTED_WITH_NOTES"
    REJECTED = "REJECTED"
    REGISTERED = "REGISTERED"
    PENDING_SUBMISSION = "PENDING_SUBMISSION"
    DEMO_NOT_SENT = "DEMO_NOT_SENT"
    PENDING_SUNAT = "PENDING_SUNAT"
    EXCEPTION = "EXCEPTION"
    UNKNOWN = "UNKNOWN"


_ACCEPTED = {Outcome.ACCEPTED, Outcome.ACCEPTED_WITH_NOTES}
_FINAL = _ACCEPTED | {Outcome.REJECTED}


def classify_envelope(success: Any, state_type_id: str | None, response_code: str | None, notes: list[str]) -> Outcome:
    """Clasifica el sobre de integración en el orden documentado en SDK_SPEC.md."""
    if state_type_id == "05":
        return Outcome.ACCEPTED_WITH_NOTES if notes else Outcome.ACCEPTED
    if state_type_id == "09":
        return Outcome.REJECTED
    if success is False:
        return Outcome.EXCEPTION
    if state_type_id == "01":
        return Outcome.REGISTERED
    if state_type_id == "03":
        if response_code == "PENDING_SUBMISSION":
            return Outcome.PENDING_SUBMISSION
        if response_code == "DEMO_NOT_SENT":
            return Outcome.DEMO_NOT_SENT
        return Outcome.PENDING_SUNAT
    if state_type_id == "11":
        return Outcome.EXCEPTION
    return Outcome.UNKNOWN


def _str_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def _int_or_none(value: Any) -> int | None:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def _notes(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [n if isinstance(n, str) else str(n) for n in value]
    return [str(value)]


@dataclass(frozen=True)
class Links:
    xml: str | None = None
    pdf: str | None = None
    cdr: str | None = None
    qr: str | None = None


@dataclass(frozen=True)
class IssueResult:
    success: bool
    outcome: Outcome
    id: int | None = None
    external_id: str | None = None
    number: str | None = None
    filename: str | None = None
    state_type_id: str | None = None
    state_type_description: str | None = None
    hash: str | None = None
    environment: str | None = None
    ticket: str | None = None
    links: Links = field(default_factory=Links)
    response_code: str | None = None
    response_description: str | None = None
    notes: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_accepted(self) -> bool:
        return self.outcome in _ACCEPTED

    @property
    def is_final(self) -> bool:
        return self.outcome in _FINAL

    @property
    def is_pending(self) -> bool:
        return not self.is_final and self.outcome is not Outcome.UNKNOWN

    @classmethod
    def from_envelope(cls, body: Mapping[str, Any]) -> "IssueResult":
        data = body.get("data") or {}
        links = body.get("links") or {}
        response = body.get("response") or {}
        state = _str_or_none(data.get("state_type_id"))
        code = _str_or_none(response.get("code"))
        notes = _notes(response.get("notes"))
        success = body.get("success")
        return cls(
            success=bool(success),
            outcome=classify_envelope(success, state, code, notes),
            id=_int_or_none(data.get("id")),
            external_id=_str_or_none(data.get("external_id")),
            number=_str_or_none(data.get("number")),
            filename=_str_or_none(data.get("filename")),
            state_type_id=state,
            state_type_description=_str_or_none(data.get("state_type_description")),
            hash=_str_or_none(data.get("hash")),
            environment=_str_or_none(data.get("environment")),
            ticket=_str_or_none(data.get("ticket")),
            links=Links(
                xml=links.get("xml"),
                pdf=links.get("pdf"),
                cdr=links.get("cdr"),
                qr=links.get("qr"),
            ),
            response_code=code,
            response_description=_str_or_none(response.get("description") or response.get("message")),
            notes=notes,
            raw=dict(body),
        )


_ANNULMENT_SUNAT = {
    "ACEPTADO": Outcome.ACCEPTED,
    "RECHAZADO": Outcome.REJECTED,
    "PENDIENTE": Outcome.PENDING_SUNAT,
    "EXCEPCION": Outcome.EXCEPTION,
}


@dataclass(frozen=True)
class AnnulmentResult:
    outcome: Outcome
    id: int | None = None
    external_id: str | None = None
    kind: str | None = None
    status: str | None = None
    sunat_status: str | None = None
    ticket: str | None = None
    file_name: str | None = None
    hash: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_accepted(self) -> bool:
        return self.outcome is Outcome.ACCEPTED

    @property
    def is_final(self) -> bool:
        return self.outcome in _FINAL

    @classmethod
    def from_body(cls, body: Mapping[str, Any]) -> "AnnulmentResult":
        sunat_status = _str_or_none(body.get("sunatStatus"))
        status = _str_or_none(body.get("status"))
        if sunat_status in _ANNULMENT_SUNAT:
            outcome = _ANNULMENT_SUNAT[sunat_status]
        elif sunat_status is None and status in {"PENDING_SUBMISSION", "PENDING", "SIGNED"}:
            outcome = Outcome.PENDING_SUBMISSION
        else:
            outcome = Outcome.UNKNOWN
        return cls(
            outcome=outcome,
            id=_int_or_none(body.get("id")),
            external_id=_str_or_none(body.get("externalId")),
            kind=_str_or_none(body.get("kind")),
            status=status,
            sunat_status=sunat_status,
            ticket=_str_or_none(body.get("ticket")),
            file_name=_str_or_none(body.get("fileName")),
            hash=_str_or_none(body.get("hash")),
            raw=dict(body),
        )
