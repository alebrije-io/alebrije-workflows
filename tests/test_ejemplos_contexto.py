"""Prueba local: el context_id de cada ejemplo es el que manda su productor real.

Reglas (medidas en los productores, no inventadas):
  1. membresias.* y evaluaciones.* publican por el poller del outbox de common-go
     (outbox/poller.go buildEnvelope): el sobre NO lleva context_id, trace_id ni
     producer.version ("intentionally omitted"); producer = {"service": "outbox-poller"}.
  2. membresias.* llevan la sucursal en data.context_id (UUID, ConSucursal).
     evaluaciones.session.closed tambien; next_evaluation.scheduled no la lleva (hueco del
     productor: PayloadProxima no la pone; ver pendiente).
  3. membership.activated trae data.inicio y data.fin (RFC3339 UTC), fin > inicio.
  4. payments.* no lleva context_id ni trace_id en el sobre. Camino medido en
     alebrije-mod-payments-go (origin/main):
       payments.payment.completed tiene DOS publicadores reales:
         a) MercadoPago con tx -> outbox.EmitEvent (service/outbox_publisher.go:122, camino con
            tx de HybridEventPublisher, hybrid_publisher.go:82-83) -> poller de common-go v0.12.4
            (outbox/poller.go:498-516): producer {"service": "outbox-poller"}, sin version.
         b) Stripe sin tx (webhook_ingest.go:1432, emitPaymentCompleted(ctx, nil, ...), ruta
            cableada en router.go:1054) y fallback de MercadoPago sin beginner
            (webhook_ingest.go:601) -> hybrid_publisher.go:88 -> event_publisher.go:228-247
            -> buildFallbackEnvelope (:280-295): producer {"service": "alebrije-mod-payments-go"},
            sin version.
         En ambos: sin context_id, trace_id ni producer.version, y data.tenant_id
         (outbox_publisher.go:100; event_publisher.go:232). El ejemplo canonico usa el del poller;
         la regla acepta los dos. data solo trae lo que emiten ambos caminos (payment_id, link_id,
         tenant_id, contact_phone, amount, currency, method, contact_id y referencia/monedas
         opcionales), no invoice_id, provider, provider_transaction_id, settled_at ni metadata.
       payments.subscription.renewed|past_due|unpaid -> RedisEventPublisher.PublishSubscriptionLifecycle
         (event_publisher.go:383, llamado desde renewal_worker.go:401) -> buildFallbackEnvelope
         (event_publisher.go:280-295): producer {"service": "alebrije-mod-payments-go"}, sin version.
         Ese respaldo NO manda period_start/period_end (subscriptionLifecyclePayload,
         renewal_worker.go:498). Solo el sobre del OUTBOX (producer outbox-poller) los lleva:
         addLifecyclePeriod, lifecycle_outbox.go:107-121 (period_* y next_period_*), RFC3339 UTC; el ejemplo de renewed es
         el del outbox. period_* en el sobre de respaldo se rechaza.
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


def _rfc3339_o_none(valor: object) -> datetime | None:
    """RFC3339 UTC (termina en Z) o None si no lo es; nunca lanza."""
    if not isinstance(valor, str) or not valor.endswith("Z"):
        return None
    try:
        return datetime.fromisoformat(valor[:-1] + "+00:00")
    except ValueError:
        return None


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


PAYMENTS_POLLER = ["payments.payment.completed"]
PRODUCERS_COMPLETED = (
    {"service": "outbox-poller"},
    {"service": "alebrije-mod-payments-go"},
)
DATA_NO_EMITIDA = (
    "invoice_id",
    "provider",
    "provider_transaction_id",
    "settled_at",
    "metadata",
)
# Lista blanca del data de payment.completed, medida en el productor (origin/main de
# alebrije-mod-payments-go): outbox_publisher.go:97-110 (camino con tx) y
# event_publisher.go:229-242 (camino sin tx) arman payment_id, link_id, tenant_id,
# contact_phone, amount, currency, method; contact_id si hay contacto (:106-108 / :238-240);
# reference_type y reference_id via addReferenceToEvent (event_publisher.go:422-428);
# amount_total y coins_amount via addCoinsToEvent (event_publisher.go:411-418); canal via
# addCanalToEvent (event_publisher.go:435, llamado en outbox_publisher.go:111 y
# event_publisher.go:243; payments 8b9b935, Mottain §2) cuando la liga lo trae;
# attributed_context_id, branch_context_id y sold_context_id via addSucursalToEvent
# (sucursal_del_evento.go, llamado en outbox_publisher.go:113 y event_publisher.go:245;
# ADR-198, payments 0.1.217), uuid o null, siempre que el pago sale de una liga.
DATA_COMPLETED_EMITIDA = frozenset(
    {
        "payment_id",
        "link_id",
        "tenant_id",
        "contact_phone",
        "amount",
        "currency",
        "method",
        "contact_id",
        "reference_type",
        "reference_id",
        "amount_total",
        "coins_amount",
        "canal",
        "attributed_context_id",
        "branch_context_id",
        "sold_context_id",
    }
)
# Lista blanca del data de las suscripciones: renewal_worker.go:458-467
# (subscriptionLifecyclePayload: subscription_id, status, y reference_type/reference_id si la
# suscripcion cuelga de un objeto) mas amount y currency de addChargedAmount
# (renewal_worker.go:419-445, llamado en :398 para los tres tipos).
DATA_SUSCRIPCION_EMITIDA = frozenset(
    {
        "subscription_id",
        "status",
        "reference_type",
        "reference_id",
        "amount",
        "currency",
    }
)
# period_* y next_period_*: solo los escribe addLifecyclePeriod (lifecycle_outbox.go:107-121),
# camino del outbox: period_* del periodo que termino y next_period_* del que abrio el avance.
DATA_PERIODO_OUTBOX = frozenset(
    {"period_start", "period_end", "next_period_start", "next_period_end"}
)
# Pares (inicio, fin) de DATA_PERIODO_OUTBOX: el fin va despues del inicio cuando vienen los dos.
PARES_PERIODO_OUTBOX = (
    ("period_start", "period_end"),
    ("next_period_start", "next_period_end"),
)
PRODUCER_RESPALDO = {"service": "alebrije-mod-payments-go"}
PRODUCER_OUTBOX = {"service": "outbox-poller"}
PAYMENTS_FALLBACK = PAYMENTS[2:]


def errores_sobre_completed(doc: dict) -> list[str]:
    errs = errores_sin_context_id(doc)
    if "trace_id" in doc:
        errs.append("el sobre de completed no lleva trace_id")
    if doc.get("producer") not in PRODUCERS_COMPLETED:
        errs.append(
            "producer debe ser outbox-poller o alebrije-mod-payments-go, sin version"
        )
    for campo in doc.get("data", {}):
        if campo not in DATA_COMPLETED_EMITIDA:
            errs.append(f"data.{campo} no lo emite ningun camino")
    return errs


def errores_sobre_fallback_payments(doc: dict) -> list[str]:
    errs = errores_sin_context_id(doc)
    if "trace_id" in doc:
        errs.append("el sobre de fallback no lleva trace_id")
    if doc.get("producer") != PRODUCER_RESPALDO:
        errs.append("producer debe ser {'service': 'alebrije-mod-payments-go'}")
    for campo in doc.get("data", {}):
        if campo not in DATA_SUSCRIPCION_EMITIDA:
            errs.append(f"data.{campo} no lo emite renewal_worker")
    return errs


def errores_sobre_suscripcion(doc: dict) -> list[str]:
    """Sobre de una suscripcion: respaldo (sin period_*) u outbox (period_* permitidos)."""
    if doc.get("producer") != PRODUCER_OUTBOX:
        return errores_sobre_fallback_payments(doc)
    errs = errores_sin_context_id(doc)
    if "trace_id" in doc:
        errs.append("el sobre del outbox no lleva trace_id")
    data = doc.get("data", {})
    for campo in data:
        if campo not in DATA_SUSCRIPCION_EMITIDA | DATA_PERIODO_OUTBOX:
            errs.append(f"data.{campo} no lo emite el outbox")
    validos = {}
    for campo in sorted(DATA_PERIODO_OUTBOX & set(data)):
        valor = _rfc3339_o_none(data[campo])
        if valor is None:
            errs.append(f"data.{campo} debe ser RFC3339 UTC")
        else:
            validos[campo] = valor
    for inicio, fin in PARES_PERIODO_OUTBOX:
        if inicio in validos and fin in validos and validos[fin] <= validos[inicio]:
            errs.append(f"{fin} debe ser posterior a {inicio}")
    return errs


@pytest.mark.parametrize("tipo", PAYMENTS)
def test_regla4_payments_sin_context_id(tipo):
    assert errores_sin_context_id(_doc(tipo)) == []


def test_regla4_mutacion_payments_con_context_id():
    doc = copy.deepcopy(_doc(PAYMENTS[0]))
    doc["context_id"] = "main"
    assert errores_sin_context_id(doc)


@pytest.mark.parametrize("tipo", PAYMENTS_POLLER)
def test_regla4_payment_completed_lleva_el_sobre_de_un_publicador_real(tipo):
    assert errores_sobre_completed(_doc(tipo)) == []


def test_regla4_completed_acepta_el_sobre_real_de_stripe():
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc["producer"] = {"service": "alebrije-mod-payments-go"}
    assert errores_sobre_completed(doc) == []


@pytest.mark.parametrize("campo", ["context_id", "trace_id"])
def test_regla4_mutacion_completed_con_campo_inventado(campo):
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc[campo] = "x"
    assert errores_sobre_completed(doc)


@pytest.mark.parametrize("servicio", ["outbox-poller", "alebrije-mod-payments-go"])
def test_regla4_mutacion_completed_con_version(servicio):
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc["producer"] = {"service": servicio, "version": "0.5.12"}
    assert errores_sobre_completed(doc)


def test_regla4_mutacion_completed_con_producer_ajeno():
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc["producer"] = {"service": "otro"}
    assert errores_sobre_completed(doc)


@pytest.mark.parametrize("campo", DATA_NO_EMITIDA)
def test_regla4_mutacion_completed_con_data_no_emitida(campo):
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc["data"][campo] = "x"
    assert errores_sobre_completed(doc)


@pytest.mark.parametrize("campo", ["receipt_url", "payer_email"])
def test_regla4_mutacion_completed_con_data_inventada(campo):
    doc = copy.deepcopy(_doc(PAYMENTS_POLLER[0]))
    doc["data"][campo] = "x"
    errs = errores_sobre_completed(doc)
    assert errs == [f"data.{campo} no lo emite ningun camino"]


@pytest.mark.parametrize("tipo", PAYMENTS)
def test_regla4_el_data_del_ejemplo_esta_en_la_lista_blanca_del_productor(tipo):
    permitido = (
        DATA_COMPLETED_EMITIDA
        if tipo == PAYMENTS[0]
        else DATA_SUSCRIPCION_EMITIDA | DATA_PERIODO_OUTBOX
    )
    assert set(_doc(tipo)["data"]) <= permitido


def test_regla4_completed_data_lleva_tenant_id_del_sobre():
    doc = _doc(PAYMENTS_POLLER[0])
    assert doc["data"]["tenant_id"] == doc["tenant_id"]


@pytest.mark.parametrize("tipo", PAYMENTS_FALLBACK)
def test_regla4_suscripciones_llevan_el_sobre_de_fallback(tipo):
    assert errores_sobre_fallback_payments(_doc(tipo)) == []


@pytest.mark.parametrize("tipo", PAYMENTS_FALLBACK)
def test_regla4_mutacion_suscripcion_con_trace_id(tipo):
    doc = copy.deepcopy(_doc(tipo))
    doc["trace_id"] = "4bf92f3577b34da6a3ce929d0e0e4736"
    assert errores_sobre_fallback_payments(doc)


@pytest.mark.parametrize("tipo", PAYMENTS_FALLBACK)
def test_regla4_mutacion_suscripcion_con_version_o_poller(tipo):
    con_version = copy.deepcopy(_doc(tipo))
    con_version["producer"]["version"] = "0.1.189"
    assert errores_sobre_fallback_payments(con_version)
    poller = copy.deepcopy(_doc(tipo))
    poller["producer"] = {"service": "outbox-poller"}
    assert errores_sobre_fallback_payments(poller)


@pytest.mark.parametrize("campo", ["tenant_id", "invoice_id"])
@pytest.mark.parametrize("tipo", PAYMENTS_FALLBACK)
def test_regla4_mutacion_suscripcion_con_data_inventada(tipo, campo):
    doc = copy.deepcopy(_doc(tipo))
    doc["data"][campo] = "x"
    assert errores_sobre_fallback_payments(doc) == [
        f"data.{campo} no lo emite renewal_worker"
    ]


RENEWED = "payments.subscription.renewed"


def _renewed_respaldo_con_period() -> dict:
    """Sobre de la ruta de respaldo (producer alebrije-mod-payments-go) con period_*."""
    doc = copy.deepcopy(_doc(RENEWED))
    doc["producer"] = dict(PRODUCER_RESPALDO)
    return doc


def test_regla4_renewed_lleva_el_sobre_del_outbox_con_period():
    doc = _doc(RENEWED)
    assert doc["producer"] == PRODUCER_OUTBOX
    assert DATA_PERIODO_OUTBOX <= set(doc["data"])
    assert errores_sobre_suscripcion(doc) == []


def test_regla4_respaldo_sin_period_es_valido():
    doc = _renewed_respaldo_con_period()
    for campo in DATA_PERIODO_OUTBOX:
        del doc["data"][campo]
    assert errores_sobre_suscripcion(doc) == []


@pytest.mark.parametrize("campo", sorted(DATA_PERIODO_OUTBOX))
def test_regla4_mutacion_respaldo_con_period_se_rechaza(campo):
    doc = _renewed_respaldo_con_period()
    for otro in DATA_PERIODO_OUTBOX - {campo}:
        del doc["data"][otro]
    assert errores_sobre_suscripcion(doc) == [
        f"data.{campo} no lo emite renewal_worker"
    ]


def test_regla4_mutacion_respaldo_con_los_dos_period_se_rechaza():
    errs = errores_sobre_suscripcion(_renewed_respaldo_con_period())
    assert len(errs) == len(DATA_PERIODO_OUTBOX)


def test_regla4_outbox_acepta_el_sobre_real_con_next_period():
    """lifecycle_outbox.go:115-121 escribe next_period_* en el mismo sobre que period_*."""
    doc = _doc(RENEWED)
    assert {"next_period_start", "next_period_end"} <= set(doc["data"])
    assert errores_sobre_suscripcion(doc) == []


@pytest.mark.parametrize("campo", ["period_start", "period_end", "next_period_start", "next_period_end"])
@pytest.mark.parametrize("basura", ["basura Z", "2026-13-45T00:00:00Z", 7, "2026-06-18T15:42:07"])
def test_regla4_outbox_period_no_fecha_devuelve_error_sin_lanzar(campo, basura):
    doc = copy.deepcopy(_doc(RENEWED))
    doc["data"][campo] = basura
    assert errores_sobre_suscripcion(doc) == [f"data.{campo} debe ser RFC3339 UTC"]


def test_regla4_outbox_next_period_invertido_se_rechaza():
    doc = copy.deepcopy(_doc(RENEWED))
    doc["data"]["next_period_end"] = doc["data"]["next_period_start"]
    assert errores_sobre_suscripcion(doc) == [
        "next_period_end debe ser posterior a next_period_start"
    ]


def test_regla4_mutacion_outbox_con_period_fuera_de_utc_o_invertido():
    doc = copy.deepcopy(_doc(RENEWED))
    doc["data"]["period_end"] = "2026-06-18T09:42:07-06:00"
    assert errores_sobre_suscripcion(doc) == ["data.period_end debe ser RFC3339 UTC"]
    doc = copy.deepcopy(_doc(RENEWED))
    doc["data"]["period_end"] = doc["data"]["period_start"]
    assert errores_sobre_suscripcion(doc) == ["period_end debe ser posterior a period_start"]


def test_regla4_mutacion_outbox_con_trace_id_o_data_inventada():
    doc = copy.deepcopy(_doc(RENEWED))
    doc["trace_id"] = "4bf92f3577b34da6a3ce929d0e0e4736"
    doc["data"]["invoice_id"] = "x"
    assert len(errores_sobre_suscripcion(doc)) == 2


def test_regla5_agenda_con_uuid():
    assert errores_agenda(_doc(AGENDA)) == []


def test_regla5_mutacion_agenda_main():
    doc = copy.deepcopy(_doc(AGENDA))
    doc["context_id"] = "main"
    assert errores_agenda(doc)
