"""Esquemas v1 de los eventos de Mottain (membresias, evaluaciones, payments.subscription,
auth.customer_account, agenda.class_session.cancelled y agenda.external_visit.recorded).

Sin esquema, validateEvent deja pasar el evento; con esquema lo bloquea si contradice al
productor. Cada prueba lleva un ejemplo con la forma EXACTA que arma el codigo productor
(el archivo y la funcion se citan en la descripcion de cada esquema) y casos que deben
rechazarse: falta de un obligatorio, tipo equivocado y, en evaluaciones, un valor
fisiologico (D9).

Ejecutar:
    python3 -m pytest tests/test_event_schemas_mottain.py -v
"""

from __future__ import annotations

import copy
import glob
import json
import os
import sys

from jsonschema import Draft7Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(REPO_ROOT, "event-schemas")

TENANT = "11111111-1111-1111-1111-111111111111"
MEMBRESIA = "22222222-2222-2222-2222-222222222222"
CONTACTO = "33333333-3333-3333-3333-333333333333"
PLAN = "44444444-4444-4444-4444-444444444444"
COMPRA = "55555555-5555-5555-5555-555555555555"
RESERVA = "66666666-6666-6666-6666-666666666666"
SESION = "77777777-7777-7777-7777-777777777777"
PRUEBA = "88888888-8888-8888-8888-888888888888"
CONTEXTO = "99999999-9999-9999-9999-999999999999"
PAGO = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
REEMBOLSO = "c1c1c1c1-c1c1-4c1c-8c1c-c1c1c1c1c1c1"
LIGA = "a3a3a3a3-a3a3-4a3a-8a3a-a3a3a3a3a3a3"
DISPUTA = "d1d1d1d1-d1d1-4d1d-8d1d-d1d1d1d1d1d1"
TAREA = "a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1"
USUARIO = "b1b1b1b1-b1b1-4b1b-8b1b-b1b1b1b1b1b1"


def _registry() -> Registry:
    resources = []
    for path in glob.glob(os.path.join(SCHEMA_DIR, "*.json")):
        with open(path) as fh:
            doc = json.load(fh)
        if doc.get("$id"):
            resources.append(
                (doc["$id"], Resource.from_contents(doc, default_specification=DRAFT7))
            )
    return Registry().with_resources(resources)


def _validator(event_type: str) -> Draft7Validator:
    with open(os.path.join(SCHEMA_DIR, f"{event_type}.v1.json")) as fh:
        return Draft7Validator(json.load(fh), registry=_registry())


def _sobre(event_type: str, data: dict, servicio: str) -> dict:
    """El sobre del outbox (common-go outbox.Poller.buildEnvelope)."""
    return {
        "event_id": "0190b8c0-2222-7a4b-9c2d-3e4f5a6b7c8d",
        "event_type": event_type,
        "event_version": "1.0",
        "tenant_id": TENANT,
        "timestamp": "2026-12-01T12:00:00Z",
        "producer": {"service": servicio},
        "data": data,
    }


def _errores(event_type: str, evento: dict) -> list[str]:
    return [e.message for e in _validator(event_type).iter_errors(evento)]


def _sin(data: dict, *llaves: str) -> dict:
    return {k: v for k, v in data.items() if k not in llaves}


# ---------------------------------------------------------------------------
# Ejemplos con la forma real de cada productor: (event_type, data, servicio)
# ---------------------------------------------------------------------------
MEMB = "alebrije-mod-membresias-go"
EVAL = "alebrije-mod-evaluaciones-go"
PAY = "alebrije-mod-payments-go"
AUTH = "alebrije-svc-auth"

EJEMPLOS: list[tuple[str, dict, str]] = [
    # service/membresias/vender.go
    (
        "membresias.membership.activated",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "plan_id": PLAN,
            "inicio": "2026-12-01T12:00:00Z",
            "fin": None,
        },
        MEMB,
    ),
    # service/compras/eventos.go
    (
        "membresias.membership.activated",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "plan_id": PLAN,
            "amount_cents": 129900,
            "amount_paid": "1299.00",
            "origin": "pago",
            "kind": "creditos",
            "phone_e164": "+5215512345678",
            "compra_id": COMPRA,
        },
        MEMB,
    ),
    # service/reconciliador/pgstore.go
    (
        "membresias.membership.expired",
        {
            "tenant_id": TENANT,
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "plan_id": PLAN,
            "fin": "2026-11-30T23:59:59Z",
            "creditos_vencidos": 3,
        },
        MEMB,
    ),
    # service/membresias/estado.go (Congelar)
    (
        "membresias.membership.frozen",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "desde": "2026-12-01T12:00:00Z",
            "hasta": None,
        },
        MEMB,
    ),
    # service/membresias/estado.go (Cancelar al cierre)
    (
        "membresias.membership.cancelled",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "cuando": "al_cierre",
            "efectiva_en": "2026-12-31T23:59:59Z",
        },
        MEMB,
    ),
    # service/membresias/cambioplan.go
    (
        "membresias.membership.cancelled",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "cuando": "inmediata",
            "motivo": "cambio_de_plan",
        },
        MEMB,
    ),
    # service/creditos/servicio.go (titular: person_id vacio)
    (
        "membresias.credit.consumed",
        {"reserva_id": RESERVA, "membership_id": MEMBRESIA, "person_id": ""},
        MEMB,
    ),
    # service/reconciliador/pgstore.go
    (
        "membresias.credit.low",
        {
            "tenant_id": TENANT,
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "plan_id": PLAN,
            "saldo": 1,
            "umbral": 2,
        },
        MEMB,
    ),
    # service/compras/eventos.go
    (
        "membresias.payment.sin_servicio",
        {
            "membership_id": MEMBRESIA,
            "contact_id": CONTACTO,
            "compra_id": COMPRA,
            "estado": "cancelada",
            "amount_cents": 129900,
            "amount_paid": "1299.00",
            "subscription_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "event_id": "0190b8c0-3333-7a4b-9c2d-3e4f5a6b7c8d",
        },
        MEMB,
    ),
    # service/sesiones/captura.go (alCerrarTx)
    (
        "evaluaciones.session.closed",
        {
            "session_id": SESION,
            "contact_id": CONTACTO,
            "test_type_id": PRUEBA,
            "context_id": CONTEXTO,
            "realizada_at": "2026-12-01T11:30:00Z",
        },
        EVAL,
    ),
    # service/zonas/programar.go
    (
        "evaluaciones.next_evaluation.scheduled",
        {
            "session_id": SESION,
            "contact_id": CONTACTO,
            "test_type_id": PRUEBA,
            "proxima_fecha": "2027-03-01T11:30:00Z",
            "zona_horaria": "America/Mexico_City",
        },
        EVAL,
    ),
    # service/renewal_worker.go subscriptionLifecyclePayload (con referencia ADR-133)
    (
        "payments.subscription.renewed",
        {
            "subscription_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "status": "active",
            "reference_type": "membership_purchase",
            "reference_id": COMPRA,
            "amount": "1299.00",
            "currency": "MXN",
        },
        PAY,
    ),
    # idem, sin referencia: emite solo subscription_id y status
    (
        "payments.subscription.past_due",
        {
            "subscription_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "status": "past_due",
        },
        PAY,
    ),
    (
        "payments.subscription.unpaid",
        {
            "subscription_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "status": "unpaid",
            "reference_type": "membership_purchase",
            "reference_id": COMPRA,
        },
        PAY,
    ),
    # app/services/customer_auth_service.py
    (
        "auth.customer_account.created",
        {"account_id": "cccccccc-cccc-cccc-cccc-cccccccccccc", "contact_id": CONTACTO},
        AUTH,
    ),
    (
        "auth.customer_account.deleted",
        {"account_id": "cccccccc-cccc-cccc-cccc-cccccccccccc", "contact_id": CONTACTO},
        AUTH,
    ),
    # payments: service/payment_reversal_events.go publishMembershipRefund (96-111), por el outbox
    (
        "payments.payment.refunded",
        {
            "payment_id": PAGO,
            "refund_id": REEMBOLSO,
            "link_id": LIGA,
            "refund_amount": "300.00",
            "refunded_total": "300.00",
            "payment_amount": "1299.00",
            "currency": "MXN",
            "link_status": "refunded",
            "refund_origin": "manual",
            "reference_type": "membership_purchase",
            "reference_id": COMPRA,
            "contact_id": CONTACTO,
        },
        PAY,
    ),
    # payments: service/payment_reversal_events.go publishMembershipChargeback (125-136), por el outbox
    (
        "payments.payment.disputed",
        {
            "dispute_id": DISPUTA,
            "payment_id": PAGO,
            "link_id": LIGA,
            "kind": "chargeback",
            "status": "open",
            "reference_type": "membership_purchase",
            "reference_id": COMPRA,
            "contact_id": CONTACTO,
        },
        PAY,
    ),
]

# El unico evento plano (sin sobre): lib/alebrije_agenda/event_publisher.ex
CLASE_CANCELADA = {
    "event_type": "agenda.class_session.cancelled",
    "class_session_id": "dddddddd-dddd-dddd-dddd-dddddddddddd",
    "tenant_id": TENANT,
    "calendar_id": "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
    "context_id": CONTEXTO,
    "service_type_id": "ffffffff-ffff-ffff-ffff-ffffffffffff",
    "starts_at": "2026-12-02 18:00:00Z",
    "reason": "clase_cancelada_por_negocio",
    "reservas_canceladas": 4,
    "espera_canceladas": 1,
}

# Plano como el anterior: lib/alebrije_agenda/event_publisher.ex (visita registrada desde fuera).
VISITA_EXTERNA = {
    "event_type": "agenda.external_visit.recorded",
    "appointment_id": "a1a2a3a4-a5a6-4a7a-8a8a-a9aaabacadae",
    "tenant_id": TENANT,
    "calendar_id": "e1e2e3e4-e5e6-4e7e-8e8e-e9eaebecedee",
    "contact_phone": "+5215512345678",
    "status": "completed",
}

# Planos, XADD directo con xaddValidated (alebrije-mod-crm-go internal/service/redis_publisher.go):
# ContactErased (323-329) y TaskReminder (342 y siguientes); xaddValidated estampa event_type.
CONTACTO_BORRADO = {
    "event_type": "crm.contact.erased",
    "contact_id": CONTACTO,
    "tenant_id": TENANT,
}

TAREA_RECORDATORIO = {
    "event_type": "crm.task.reminder",
    "task_id": TAREA,
    "tenant_id": TENANT,
    "assigned_to": USUARIO,
    "title": "Llamar para dar seguimiento",
    "due_at": "2026-12-02T18:00:00Z",
}

# tipo -> (ejemplo plano, obligatorios que el productor SIEMPRE manda, escrito a mano)
PLANOS_CRM: dict[str, tuple[dict, tuple[str, ...]]] = {
    "crm.contact.erased": (CONTACTO_BORRADO, ("event_type", "contact_id", "tenant_id")),
    "crm.task.reminder": (
        TAREA_RECORDATORIO,
        ("event_type", "task_id", "tenant_id", "assigned_to", "title", "due_at"),
    ),
}

ENVELOPADOS = sorted({e[0] for e in EJEMPLOS})


def test_every_new_event_has_a_schema_and_an_example():
    esperados = {
        "membresias.membership.activated",
        "membresias.membership.expired",
        "membresias.membership.frozen",
        "membresias.membership.cancelled",
        "membresias.credit.consumed",
        "membresias.credit.low",
        "membresias.payment.sin_servicio",
        "evaluaciones.session.closed",
        "evaluaciones.next_evaluation.scheduled",
        "payments.subscription.renewed",
        "payments.subscription.past_due",
        "payments.subscription.unpaid",
        "auth.customer_account.created",
        "auth.customer_account.deleted",
        "payments.payment.refunded",
        "payments.payment.disputed",
    }
    assert set(ENVELOPADOS) == esperados
    for tipo in sorted(
        esperados
        | {
            "agenda.class_session.cancelled",
            "agenda.external_visit.recorded",
            *PLANOS_CRM,
            "membresias.base",
            "evaluaciones.base",
        }
    ):
        assert os.path.exists(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")), tipo


def test_real_producer_examples_validate():
    for tipo, data, servicio in EJEMPLOS:
        assert _errores(tipo, _sobre(tipo, data, servicio)) == [], (tipo, data)
    assert _errores("agenda.class_session.cancelled", CLASE_CANCELADA) == []
    for tipo, (plano, _req) in PLANOS_CRM.items():
        assert _errores(tipo, plano) == [], tipo


def test_wrong_event_type_and_missing_envelope_are_rejected():
    for tipo, data, servicio in EJEMPLOS:
        bueno = _sobre(tipo, data, servicio)
        assert _errores(tipo, dict(bueno, event_type="membresias.otra.cosa")), tipo
        assert _errores(tipo, _sin(bueno, "producer")), tipo
        assert _errores(tipo, _sin(bueno, "tenant_id")), tipo
        assert _errores(tipo, dict(bueno["data"], event_type=tipo)), (
            tipo
        )  # payload plano sin sobre


# Contrato escrito a mano: lo que el productor SIEMPRE manda en data (no se lee del esquema).
# Cada linea cita el sitio del productor en origin/main de su repo.
REQUERIDOS: dict[str, tuple[str, ...]] = {
    # membresias: service/membresias/vender.go (activada) y service/compras/eventos.go emitirActivada
    "membresias.membership.activated": ("membership_id", "contact_id", "plan_id"),
    # membresias: service/reconciliador/pgstore.go, payload de EventoMembresiaVencida
    # (tenant_id, membership_id, contact_id, plan_id, fin, creditos_vencidos)
    "membresias.membership.expired": (
        "tenant_id",
        "membership_id",
        "contact_id",
        "plan_id",
        "fin",
        "creditos_vencidos",
    ),
    # membresias: service/membresias/estado.go (Congelar): desde siempre; hasta puede ser nulo
    "membresias.membership.frozen": ("membership_id", "contact_id", "desde"),
    "membresias.membership.cancelled": ("membership_id", "contact_id", "cuando"),
    "membresias.credit.consumed": ("reserva_id", "membership_id", "person_id"),
    # membresias: service/reconciliador/pgstore.go, payload de credit.low
    # (tenant_id, membership_id, contact_id, plan_id, saldo, umbral)
    "membresias.credit.low": (
        "tenant_id",
        "membership_id",
        "contact_id",
        "plan_id",
        "saldo",
        "umbral",
    ),
    # membresias: service/compras/eventos.go, Emit de EventoSinServicio (membership_id, contact_id,
    # compra_id, estado, amount_cents, amount_paid, subscription_id, event_id)
    "membresias.payment.sin_servicio": (
        "membership_id",
        "contact_id",
        "compra_id",
        "estado",
        "amount_cents",
        "amount_paid",
        "subscription_id",
        "event_id",
    ),
    # evaluaciones: service/sesiones/captura.go (alCerrarTx) y service/zonas/programar.go
    "evaluaciones.session.closed": (
        "session_id",
        "contact_id",
        "test_type_id",
        "context_id",
        "realizada_at",
    ),
    "evaluaciones.next_evaluation.scheduled": (
        "session_id",
        "contact_id",
        "test_type_id",
        "proxima_fecha",
        "zona_horaria",
    ),
    # payments: service/renewal_worker.go subscriptionLifecyclePayload; amount y currency solo cuando
    # se resuelve el precio, reference_* solo con referencia: NO son obligatorios
    "payments.subscription.renewed": ("subscription_id", "status"),
    "payments.subscription.past_due": ("subscription_id", "status"),
    "payments.subscription.unpaid": ("subscription_id", "status"),
    "auth.customer_account.created": ("account_id", "contact_id"),
    "auth.customer_account.deleted": ("account_id", "contact_id"),
    # payments: service/payment_reversal_events.go; contact_id solo si la liga lo tiene: NO obligatorio
    "payments.payment.refunded": (
        "payment_id",
        "refund_id",
        "link_id",
        "refund_amount",
        "refunded_total",
        "payment_amount",
        "currency",
        "link_status",
        "refund_origin",
        "reference_type",
        "reference_id",
    ),
    "payments.payment.disputed": (
        "dispute_id",
        "payment_id",
        "link_id",
        "kind",
        "status",
        "reference_type",
        "reference_id",
    ),
}


def _requeridos_aceptados(
    tipo: str, data: dict, servicio: str, schema: dict | None = None
) -> list[str]:
    """Campos de REQUERIDOS[tipo] cuya ausencia el esquema deja pasar (debe ser vacio)."""
    if schema is None:
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            schema = json.load(fh)
    validador = Draft7Validator(schema, registry=_registry())
    return [
        c
        for c in REQUERIDOS[tipo]
        if not list(validador.iter_errors(_sobre(tipo, _sin(data, c), servicio)))
    ]


def test_required_table_covers_every_event_and_every_example_carries_it():
    assert set(REQUERIDOS) == set(ENVELOPADOS)
    for tipo, data, _servicio in EJEMPLOS:
        assert set(REQUERIDOS[tipo]) <= set(data), (
            tipo,
            set(REQUERIDOS[tipo]) - set(data),
        )


def test_each_required_field_is_enforced():
    """El contrato sale de REQUERIDOS (escrito a mano), no del esquema: quitar un requerido falla."""
    for tipo, data, servicio in EJEMPLOS:
        assert _requeridos_aceptados(tipo, data, servicio) == [], tipo


def test_mutation_dropping_a_required_from_the_schema_is_caught():
    """Si alguien quita un requerido del esquema, la tabla lo detecta (antes pasaba en silencio)."""
    for tipo, campo in (
        ("membresias.membership.activated", "contact_id"),
        ("membresias.membership.expired", "creditos_vencidos"),
        ("membresias.credit.low", "tenant_id"),
        ("membresias.payment.sin_servicio", "subscription_id"),
        ("payments.payment.refunded", "refund_id"),
        ("payments.payment.disputed", "dispute_id"),
    ):
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            mutado = json.load(fh)
        requeridos = mutado["allOf"][1]["properties"]["data"]["required"]
        assert campo in requeridos, (tipo, campo)
        requeridos.remove(campo)
        data, servicio = next(
            (d, sv) for t, d, sv in EJEMPLOS if t == tipo and campo in d
        )
        assert campo in _requeridos_aceptados(tipo, data, servicio, mutado), (
            tipo,
            campo,
        )


def test_producer_always_sent_fields_are_required_by_the_schema():
    # membership.expired / credit.low / payment.sin_servicio: el esquema exigia menos que el productor.
    for tipo, campo in (
        ("membresias.membership.expired", "tenant_id"),
        ("membresias.membership.expired", "creditos_vencidos"),
        ("membresias.credit.low", "tenant_id"),
        ("membresias.payment.sin_servicio", "subscription_id"),
    ):
        data, servicio = next((d, sv) for t, d, sv in EJEMPLOS if t == tipo)
        assert _errores(tipo, _sobre(tipo, _sin(data, campo), servicio)), (tipo, campo)


def test_subscription_amount_and_currency_stay_optional():
    for tipo in (
        "payments.subscription.renewed",
        "payments.subscription.past_due",
        "payments.subscription.unpaid",
    ):
        assert (
            _errores(
                tipo,
                _sobre(
                    tipo,
                    {
                        "subscription_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                        "status": "active",
                    },
                    PAY,
                ),
            )
            == []
        ), tipo


def test_id_fields_declare_uuid_and_timestamps_declare_date_time():
    """El validador de jsonschema de este repo no afirma `format`; los de common-go y
    common-ex si. Lo que se puede probar aqui es que cada campo de id y de fecha lo declare."""
    for tipo in ENVELOPADOS:
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            props = json.load(fh)["allOf"][1]["properties"]["data"]["properties"]
        for nombre, regla in props.items():
            if nombre.endswith("_id") and nombre not in (
                "event_id",
                "person_id",
                "subscription_id",
                "reference_type",
            ):
                assert regla.get("format") == "uuid", (tipo, nombre)
            if nombre in (
                "inicio",
                "fin",
                "desde",
                "hasta",
                "realizada_at",
                "proxima_fecha",
                "efectiva_en",
            ):
                assert regla.get("format") == "date-time", (tipo, nombre)


def test_membership_activated_money_is_centavos_and_two_decimal_pesos():
    tipo = "membresias.membership.activated"
    _t, data, servicio = EJEMPLOS[1]
    assert _errores(tipo, _sobre(tipo, dict(data, amount_cents="129900"), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, amount_cents=-1), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, amount_paid="1299"), servicio))


def test_cancelled_cuando_is_closed_enum():
    tipo = "membresias.membership.cancelled"
    _t, data, servicio = EJEMPLOS[4]
    assert _errores(tipo, _sobre(tipo, dict(data, cuando="ayer"), servicio))


def test_credit_consumed_person_id_is_uuid_or_empty():
    tipo = "membresias.credit.consumed"
    _t, data, servicio = EJEMPLOS[6]
    persona = "abababab-abab-abab-abab-abababababab"
    assert _errores(tipo, _sobre(tipo, dict(data, person_id=persona), servicio)) == []
    assert _errores(tipo, _sobre(tipo, dict(data, person_id="no-uuid"), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, person_id=None), servicio))


def test_credit_low_counts_are_integers():
    tipo = "membresias.credit.low"
    _t, data, servicio = EJEMPLOS[7]
    assert _errores(tipo, _sobre(tipo, dict(data, saldo="1"), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, umbral=1.5), servicio))


def test_evaluaciones_events_reject_physiological_values_d9():
    for tipo in (
        "evaluaciones.session.closed",
        "evaluaciones.next_evaluation.scheduled",
    ):
        _t, data, servicio = next(e for e in EJEMPLOS if e[0] == tipo)
        prohibidas = (
            "valor",
            "valores",
            "valor_medido",
            "frecuencia_lpm",
            "peso_kg",
            "grasa_pct",
            "volumen_ml",
            "fc_bpm",
            "estatura_cm",
            "presion_mmhg",
        )
        for llave in prohibidas:
            assert _errores(
                tipo, _sobre(tipo, dict(data, **{llave: "72"}), servicio)
            ), (tipo, llave)
        # Lo que no es un valor fisiologico sigue pasando (sin falsos positivos).
        for llave in ("zona_horaria_extra", "notas", "gramaje", "pctx"):
            assert (
                _errores(tipo, _sobre(tipo, dict(data, **{llave: "x"}), servicio)) == []
            ), (tipo, llave)
    tipo = "evaluaciones.session.closed"
    _t, data, servicio = next(e for e in EJEMPLOS if e[0] == tipo)
    con_persona = dict(
        data,
        person_id="abababab-abab-abab-abab-abababababab",
        variant_id="cdcdcdcd-cdcd-cdcd-cdcd-cdcdcdcdcdcd",
    )
    assert _errores(tipo, _sobre(tipo, con_persona, servicio)) == []


def test_next_evaluation_date_and_zone_are_strings():
    tipo = "evaluaciones.next_evaluation.scheduled"
    _t, data, servicio = next(e for e in EJEMPLOS if e[0] == tipo)
    assert _errores(tipo, _sobre(tipo, dict(data, proxima_fecha=20270301), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, zona_horaria=None), servicio))


def test_subscription_reference_pair_travels_together_and_amount_is_decimal():
    for tipo in (
        "payments.subscription.renewed",
        "payments.subscription.past_due",
        "payments.subscription.unpaid",
    ):
        base = {
            "subscription_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            "status": "active",
        }
        sobre = lambda d: _sobre(tipo, d, PAY)  # noqa: E731
        assert _errores(tipo, sobre(base)) == []
        assert _errores(tipo, sobre(dict(base, reference_type="membership_purchase")))
        assert _errores(tipo, sobre(dict(base, reference_id=COMPRA)))
        par = dict(base, reference_type="membership_purchase", reference_id=COMPRA)
        assert _errores(tipo, sobre(par)) == []
        assert _errores(tipo, sobre(dict(par, amount="mil")))
        assert _errores(tipo, sobre(dict(par, amount=1299)))
        assert _errores(tipo, sobre(dict(par, amount="1299.00", currency="mxn")))
        assert _errores(tipo, sobre(dict(par, amount="1299.00", currency="MXN"))) == []


def test_customer_account_events_carry_only_ids():
    # El esquema no exige telefono ni correo; el productor tampoco los manda.
    for tipo in ("auth.customer_account.created", "auth.customer_account.deleted"):
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            props = json.load(fh)["allOf"][1]["properties"]["data"]
        assert props["required"] == ["account_id", "contact_id"], tipo
        assert not set(props["properties"]) - {"account_id", "contact_id"}, tipo


def test_class_session_cancelled_is_flat_and_requires_its_counts():
    tipo = "agenda.class_session.cancelled"
    for llave in CLASE_CANCELADA:
        assert _errores(tipo, _sin(CLASE_CANCELADA, llave)), llave
    assert _errores(tipo, dict(CLASE_CANCELADA, event_type="agenda.class_session.otra"))
    assert _errores(tipo, dict(CLASE_CANCELADA, reservas_canceladas="4"))
    assert _errores(tipo, dict(CLASE_CANCELADA, espera_canceladas=-1))
    # Un id ausente llega como cadena vacia (to_string): sigue siendo valido.
    assert (
        _errores(tipo, dict(CLASE_CANCELADA, calendar_id="", service_type_id="")) == []
    )
    # El sobre anidado NO es la forma de este evento.
    assert _errores(
        tipo, _sobre(tipo, copy.deepcopy(CLASE_CANCELADA), "alebrije-mod-agenda-ex")
    )


def test_external_visit_is_flat_and_requires_the_contact_phone():
    tipo = "agenda.external_visit.recorded"
    assert _errores(tipo, VISITA_EXTERNA) == []
    for llave in VISITA_EXTERNA:
        assert _errores(tipo, _sin(VISITA_EXTERNA, llave)), llave
    # Mutacion: sin contact_phone, o con otro tipo, el esquema debe rechazarlo.
    assert _errores(tipo, _sin(VISITA_EXTERNA, "contact_phone"))
    assert _errores(tipo, dict(VISITA_EXTERNA, contact_phone=5215512345678))
    assert _errores(tipo, dict(VISITA_EXTERNA, contact_phone=None))
    assert _errores(tipo, dict(VISITA_EXTERNA, event_type="agenda.external_visit.otra"))
    # Un telefono ausente llega como cadena vacia (to_string): sigue siendo valido.
    assert _errores(tipo, dict(VISITA_EXTERNA, contact_phone="")) == []
    # El sobre anidado NO es la forma de este evento.
    assert _errores(
        tipo, _sobre(tipo, copy.deepcopy(VISITA_EXTERNA), "alebrije-mod-agenda-ex")
    )


def _ejemplo_auth(tipo: str) -> dict:
    with open(os.path.join(SCHEMA_DIR, f"{tipo}.example.json")) as fh:
        return json.load(fh)


# Plano, sin sobre: svc-auth app/services/module_lifecycle_events.py (_outbox_row arma
# event_id, event_type, schema_version y tenant_id; build_module_lifecycle_event suma
# module_id, activo y context_id, que siempre viaja: str o None). El relay publica
# json.dumps(row.payload). Lo leen membresias y evaluaciones (internal/events/auth_consumer.go:
# event_type, tenant_id, module_id, context_id) y cada uno lo exige con su validador.
MODULO_AUTH = {
    "auth.module.activated": ("membresias", True),
    "auth.module.deactivated": ("evaluaciones", False),
}


def test_auth_module_example_matches_the_producer_shape():
    for tipo in sorted(MODULO_AUTH):
        _forma_auth(tipo)


def _forma_auth(tipo: str) -> None:
    ejemplo = _ejemplo_auth(tipo)
    modulo, activo = MODULO_AUTH[tipo]
    assert set(ejemplo) == {
        "event_id",
        "event_type",
        "schema_version",
        "tenant_id",
        "module_id",
        "activo",
        "context_id",
    }
    assert ejemplo["event_type"] == tipo
    assert ejemplo["module_id"] == modulo
    assert ejemplo["activo"] is activo
    assert _errores(tipo, ejemplo) == []
    # context_id: el productor manda str(uuid) o None, siempre presente.
    assert _errores(tipo, dict(ejemplo, context_id=CONTEXTO)) == []
    assert _errores(tipo, dict(ejemplo, context_id=None)) == []
    assert _errores(tipo, dict(ejemplo, context_id=5))
    # El sobre anidado NO es la forma de este evento.
    assert _errores(tipo, _sobre(tipo, copy.deepcopy(ejemplo), AUTH))


def test_auth_module_example_without_module_id_or_tenant_id_fails():
    for tipo in sorted(MODULO_AUTH):
        _sin_obligatorios_auth(tipo)


def _sin_obligatorios_auth(tipo: str) -> None:
    ejemplo = _ejemplo_auth(tipo)
    for llave in ("module_id", "tenant_id", "event_id", "event_type", "activo"):
        assert _errores(tipo, _sin(ejemplo, llave)), (tipo, llave)
    assert _errores(tipo, dict(ejemplo, module_id=""))
    assert _errores(tipo, dict(ejemplo, activo=not ejemplo["activo"]))
    assert _errores(tipo, dict(ejemplo, event_type="auth.module.otra"))


def test_base_schemas_need_the_domain_id():
    for dom, campo in (("membresias", "membership_id"), ("evaluaciones", "session_id")):
        v = _validator(f"{dom}.base")
        bueno = _sobre(f"{dom}.x.y", {campo: MEMBRESIA}, "svc")
        assert [e.message for e in v.iter_errors(bueno)] == []
        assert list(v.iter_errors(_sobre(f"{dom}.x.y", {}, "svc")))


def _run_standalone() -> int:
    tests = [
        (n, f)
        for n, f in sorted(globals().items())
        if n.startswith("test_") and callable(f)
    ]
    fallos = 0
    for nombre, fn in tests:
        try:
            fn()
            print(f"PASS {nombre}")
        except Exception as exc:  # reporta y cuenta; el exit del proceso lo refleja
            fallos += 1
            print(f"FAIL {nombre}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - fallos} passed, {fallos} failed, {len(tests)} total")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(_run_standalone())


# ---------------------------------------------------------------------------
# crm.contact.erased y crm.task.reminder (planos), refunded y disputed (sobre), renewed
# ---------------------------------------------------------------------------
def _ejemplo(tipo: str) -> tuple[dict, str]:
    return next((d, sv) for t, d, sv in EJEMPLOS if t == tipo)


def test_crm_flat_events_enforce_every_required_key():
    for tipo, (plano, requeridos) in PLANOS_CRM.items():
        for campo in requeridos:
            assert _errores(tipo, _sin(plano, campo)), (tipo, campo)


def test_crm_flat_events_reject_wrong_event_type_and_envelope_shape():
    for tipo, (plano, _req) in PLANOS_CRM.items():
        assert _errores(tipo, dict(plano, event_type="crm.otra.cosa")), tipo
        # un sobre (data anidada) no es el cable plano del productor
        assert _errores(tipo, _sobre(tipo, _sin(plano, "event_type"), "alebrije-mod-crm-go")), tipo


def test_crm_flat_events_reject_invalid_uuid_and_extra_keys_are_tolerated():
    for tipo, (plano, _req) in PLANOS_CRM.items():
        for campo in [c for c in plano if c.endswith("_id") or c == "assigned_to"]:
            assert _errores(tipo, dict(plano, **{campo: "no-es-uuid"})), (tipo, campo)
            assert _errores(tipo, dict(plano, **{campo: ""})), (tipo, campo)
        assert _errores(tipo, dict(plano, extra="ok")) == [], tipo


def test_task_reminder_due_at_is_utc_second_precision_and_title_is_string():
    tipo = "crm.task.reminder"
    assert _errores(tipo, dict(TAREA_RECORDATORIO, due_at="2026-12-02 18:00:00")), tipo
    assert _errores(tipo, dict(TAREA_RECORDATORIO, due_at="mañana"))
    assert _errores(tipo, dict(TAREA_RECORDATORIO, title=None))


def test_mutation_dropping_a_required_from_a_flat_crm_schema_is_caught():
    for tipo, campo in (
        ("crm.contact.erased", "contact_id"),
        ("crm.contact.erased", "tenant_id"),
        ("crm.task.reminder", "assigned_to"),
        ("crm.task.reminder", "due_at"),
    ):
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            mutado = json.load(fh)
        assert campo in mutado["required"], (tipo, campo)
        mutado["required"].remove(campo)
        plano = PLANOS_CRM[tipo][0]
        validador = Draft7Validator(mutado, registry=_registry())
        assert not list(validador.iter_errors(_sin(plano, campo))), (tipo, campo)


def test_reversal_events_money_is_decimal_string():
    tipo = "payments.payment.refunded"
    data, servicio = _ejemplo(tipo)
    for campo in ("refund_amount", "refunded_total", "payment_amount"):
        for malo in ("abc", "-5.00", "1,000.00", "300.", 300, 300.5, None, ""):
            assert _errores(tipo, _sobre(tipo, dict(data, **{campo: malo}), servicio)), (
                campo,
                malo,
            )
    assert _errores(tipo, _sobre(tipo, dict(data, currency="mxn"), servicio))


def test_reversal_events_reject_invalid_uuid_and_keep_contact_optional():
    for tipo, ids in (
        ("payments.payment.refunded", ("payment_id", "refund_id", "link_id", "reference_id")),
        ("payments.payment.disputed", ("dispute_id", "payment_id", "link_id", "reference_id")),
    ):
        data, servicio = _ejemplo(tipo)
        for campo in ids:
            assert _errores(tipo, _sobre(tipo, dict(data, **{campo: "no-es-uuid"}), servicio)), (
                tipo,
                campo,
            )
        assert _errores(tipo, _sobre(tipo, dict(data, contact_id="no-es-uuid"), servicio))
        assert _errores(tipo, _sobre(tipo, _sin(data, "contact_id"), servicio)) == [], tipo


def test_reversal_events_reject_wrong_event_type():
    for tipo in ("payments.payment.refunded", "payments.payment.disputed"):
        data, servicio = _ejemplo(tipo)
        otro = "payments.payment.disputed" if tipo.endswith("refunded") else "payments.payment.refunded"
        assert _errores(tipo, dict(_sobre(tipo, data, servicio), event_type=otro)), tipo


def test_disputed_kind_is_only_chargeback():
    tipo = "payments.payment.disputed"
    data, servicio = _ejemplo(tipo)
    assert _errores(tipo, _sobre(tipo, dict(data, kind="inquiry"), servicio))
    assert _errores(tipo, _sobre(tipo, dict(data, kind=None), servicio))


def test_renewed_period_fields_are_optional_date_time_and_cite_the_outbox_producer():
    tipo = "payments.subscription.renewed"
    data, servicio = _ejemplo(tipo)
    with open(os.path.join(SCHEMA_DIR, "payments.subscription.renewed.example.json")) as fh:
        ejemplo = json.load(fh)
    # el ejemplo lleva el sobre de la ruta Redis de respaldo (renewal_worker.go), que NO manda
    # period_*: no puede mezclarse con los campos del outbox (tests/test_ejemplos_contexto.py regla 4)
    assert ejemplo["producer"] == {"service": "alebrije-mod-payments-go"}
    assert not {"period_start", "period_end"} & set(ejemplo["data"])
    assert _errores(tipo, ejemplo) == []
    # la ruta del outbox (lifecycle_outbox.go:109-112) si los manda, en RFC3339Nano UTC
    con_periodo = dict(
        data,
        period_start="2026-11-01T12:00:00.123456789Z",
        period_end="2026-12-01T12:00:00.123456789Z",
    )
    assert _errores(tipo, _sobre(tipo, con_periodo, servicio)) == []
    with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
        props = json.load(fh)["allOf"][1]["properties"]["data"]
    for campo in ("period_start", "period_end"):
        assert props["properties"][campo]["format"] == "date-time", campo
        assert campo not in props["required"], campo
        assert "lifecycle_outbox.go" in props["properties"][campo]["description"], campo


def test_mutation_dropping_a_required_from_refunded_and_disputed_is_caught():
    for tipo, campo in (
        ("payments.payment.refunded", "refund_amount"),
        ("payments.payment.refunded", "reference_id"),
        ("payments.payment.disputed", "kind"),
        ("payments.payment.disputed", "link_id"),
    ):
        with open(os.path.join(SCHEMA_DIR, f"{tipo}.v1.json")) as fh:
            mutado = json.load(fh)
        requeridos = mutado["allOf"][1]["properties"]["data"]["required"]
        assert campo in requeridos, (tipo, campo)
        requeridos.remove(campo)
        data, servicio = _ejemplo(tipo)
        assert campo in _requeridos_aceptados(tipo, data, servicio, mutado), (tipo, campo)
