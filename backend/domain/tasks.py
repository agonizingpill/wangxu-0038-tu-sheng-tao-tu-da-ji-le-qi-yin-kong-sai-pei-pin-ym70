"""Dispatch real Huber fitting to the workshop worker."""
from core.errors import DomainError
from domain.fit_records import calculate


def run(conn, kind, payload):
    if kind == "fit_harmonics":
        return calculate(conn, payload["code"])
    raise DomainError(422, "Unknown tuning worker job")
