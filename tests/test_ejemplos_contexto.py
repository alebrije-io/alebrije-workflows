"""Prueba local: el context_id de cada ejemplo es el que manda su productor real.

Reglas (medidas en los productores, no inventadas):
  1. membresias.* y evaluaciones.* publican por el poller del outbox de common-go
     (outbox/poller.go buildEnvelope): el sobre NO lleva context_id, trace_id ni
     producer.version ("intentionally omitted"); producer = {"service": "outbox-poller"}.
  2. membresias.* llevan la sucursal en data.context_id (UUID, ConSucursal).
     evaluaciones.session.closed tambien; next_evaluation.scheduled no la lleva (hueco del
     productor: PayloadProxima no la pone; ver pendiente).
  3. membership.activated trae data.inicio y data.fin (RFC3339 UTC), fin > inicio.
  4. payments.payment.completed y payments.subscription.* sin context_id en el sobre.
  5. agenda.class_session.cancelled lleva context_id UUID (evento plano).

Cada regla tiene su mutacion sobre una copia en tmp_path.

Ejecutar:
    python3 -m pytest tests/test_ejemplos_contexto.py -v
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from datetime import datetime

import pytest

SCHEMA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "event-schemas"
)

MEMBRESIAS = [
    "membresias.membership.activated",
    "membresias.membership.expired",
    "membresias.membership.frozen",
    "membresias.membership.cancelled",
    "membresias.credit.consumed",
    "membresias.credit.low",
    "membresias.payment.sin_servicio",
]
EVALUACIONES = ["evaluaciones.session.closed", "evaluaciones.next_evaluation.scheduled"]
EVALUACIONES_CON_SUCURSAL = ["evaluaciones.session.closed"]
PAYMENTS = [
    "payments.payment.completed",
    "payments.subscription.renewed",
    "payments.subscription.past_due",
    "payments.subscription.unpaid",
]
AGENDA = "agenda.class_session.cancelled"


def _doc(tipo: str) -> dict:
    with open(os.path.join(SCHEMA_DIR, f"{tipo}.example.json"), encoding="utf-8") as f:
        return json.load(f)


def _es_uuid(valor: object) -> bool:
    try:
        uuid.UUID(str(valor))
    except ValueError:
        return False
    return isinstance(valor, str) and len(valor) == 36


def _rfc3339(valor: str) -> datetime:
    assert valor.endswith("Z"), valor
    return datetime.fromisoformat(valor[:-1] + "+00:00")


def errores_sobre_poller(doc: dict) -> list[str]:
    errs = []
    for campo in ("context_id", "trace_id"):
        if campo in doc:
            errs.append(f"el sobre del poller no lleva {campo}")
    if doc.get("producer") != {"service": "outbox-poller"}:
        errs.append("producer debe ser {'service': 'outbox-poller'}")
    return errs


def errores_data_sucursal(doc: dict) -> list[str]:
    if not _es_uuid(doc.get("data", {}).get("context_id")):
        return ["data.context_id debe ser un UUID"]
    return []


def errores_activated(doc: dict) -> list[str]:
    data = doc.get("data", {})
    if "inicio" not in data or "fin" not in data:
        return ["activated debe traer data.inicio y data.fin"]
    if _rfc3339(data["fin"]) <= _rfc3339(data["inicio"]):
        return ["fin debe ser posterior a inicio"]
    return []


def errores_sin_context_id(doc: dict) -> list[str]:
    return ["el sobre no lleva context_id"] if "context_id" in doc else []


def errores_agenda(doc: dict) -> list[str]:
    return [] if _es_uuid(doc.get("context_id")) else ["context_id debe ser UUID"]


@pytest.mark.parametrize("tipo", MEMBRESIAS + EVALUACIONES)
def test_regla1_sobre_del_poller_sin_context_id(tipo):
    assert errores_sobre_poller(_doc(tipo)) == []


@pytest.mark.parametrize("tipo", MEMBRESIAS + EVALUACIONES)
@pytest.mark.parametrize("campo", ["context_id", "trace_id"])
def test_regla1_mutacion_campo_inventado_en_el_sobre(tipo, campo):
    doc = copy.deepcopy(_doc(tipo))
    doc[campo] = "main"
    assert errores_sobre_poller(doc)


def test_regla1_mutacion_producer_con_version():
    doc = copy.deepcopy(_doc(MEMBRESIAS[0]))
    doc["producer"]["version"] = "0.1.0"
    assert errores_sobre_poller(doc)


@pytest.mark.parametrize("tipo", MEMBRESIAS + EVALUACIONES_CON_SUCURSAL)
def test_regla2_sucursal_en_data(tipo):
    assert errores_data_sucursal(_doc(tipo)) == []


@pytest.mark.parametrize("valor", ["main", None, ""])
def test_regla2_mutacion_data_context_id_no_uuid(valor):
    doc = copy.deepcopy(_doc(MEMBRESIAS[0]))
    doc["data"]["context_id"] = valor
    assert errores_data_sucursal(doc)


def test_regla2_next_evaluation_no_inventa_sucursal():
    # PayloadProxima no la manda: el ejemplo no debe fingir un campo que no llega.
    doc = _doc("evaluaciones.next_evaluation.scheduled")
    assert "context_id" not in doc and "context_id" not in doc["data"]


def test_regla3_activated_trae_inicio_y_fin():
    assert errores_activated(_doc("membresias.membership.activated")) == []


def test_regla3_mutacion_sin_fin():
    doc = copy.deepcopy(_doc("membresias.membership.activated"))
    del doc["data"]["fin"]
    assert errores_activated(doc)


def test_regla3_mutacion_fin_no_posterior():
    doc = copy.deepcopy(_doc("membresias.membership.activated"))
    doc["data"]["fin"] = doc["data"]["inicio"]
    assert errores_activated(doc)


@pytest.mark.parametrize("tipo", PAYMENTS)
def test_regla4_payments_sin_context_id(tipo):
    assert errores_sin_context_id(_doc(tipo)) == []


def test_regla4_mutacion_payments_con_context_id():
    doc = copy.deepcopy(_doc(PAYMENTS[0]))
    doc["context_id"] = "main"
    assert errores_sin_context_id(doc)


def test_regla5_agenda_con_uuid():
    assert errores_agenda(_doc(AGENDA)) == []


def test_regla5_mutacion_agenda_main():
    doc = copy.deepcopy(_doc(AGENDA))
    doc["context_id"] = "main"
    assert errores_agenda(doc)
