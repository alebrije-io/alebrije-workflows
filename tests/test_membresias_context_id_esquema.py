"""Los 7 esquemas membresias.* declaran data.context_id (y credit.consumed data.contact_id) con forma uuid.

Regla (medida en alebrije-mod-membresias-go): todo productor publica por membresias.ConSucursal
(data.context_id = sucursal de la membresia) porque el sobre del outbox.Poller omite context_id;
cadences lo lee. Va OPCIONAL en v1 (README seccion 6: pasar a requerido rompe y pide v2) y con
forma estricta: string/uuid. Las pruebas validan payloads con Draft7Validator de jsonschema, en dos
modos: con el FormatChecker estandar (mide `format: uuid`) y SIN el (mide solo el `pattern`, que es
lo que hace cumplir un validador que no aplica formatos). credit.consumed ademas declara contact_id
(opcional, uuid): cadences resuelve el telefono en crm por el.

Ejecutar (el repo no trae .venv propio; se usa el de alebrije-adapt-paperclip, jsonschema 4.26.0):
    <alebrije-adapt-paperclip>/.venv/bin/python -m pytest tests/test_membresias_context_id_esquema.py -p no:cacheprovider -q --no-cov
"""

from __future__ import annotations

import copy
import glob
import json
import os

import pytest
from jsonschema import Draft7Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

SCHEMA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "event-schemas"
)
TIPOS = [
    "membresias.membership.activated",
    "membresias.membership.expired",
    "membresias.membership.frozen",
    "membresias.membership.cancelled",
    "membresias.credit.consumed",
    "membresias.credit.low",
    "membresias.payment.sin_servicio",
]


def _carga(tipo: str, sufijo: str) -> dict:
    with open(os.path.join(SCHEMA_DIR, f"{tipo}.{sufijo}"), encoding="utf-8") as f:
        return json.load(f)


def _registry() -> Registry:
    recursos = []
    for ruta in glob.glob(os.path.join(SCHEMA_DIR, "*.json")):
        with open(ruta, encoding="utf-8") as f:
            doc = json.load(f)
        if doc.get("$id"):
            recursos.append(
                (doc["$id"], Resource.from_contents(doc, default_specification=DRAFT7))
            )
    return Registry().with_resources(recursos)


def _errores(
    tipo: str, evento: dict, *, formatos: bool = True, esquema: dict | None = None
) -> list[str]:
    v = Draft7Validator(
        esquema if esquema is not None else _carga(tipo, "v1.json"),
        registry=_registry(),
        format_checker=FormatChecker() if formatos else None,
    )
    return [e.message for e in v.iter_errors(evento)]


def _sin_pattern(esquema: dict, campo: str) -> dict:
    mutado = copy.deepcopy(esquema)
    props = mutado["allOf"][1]["properties"]["data"]["properties"]
    assert "pattern" in props.get(campo, {}), (
        f"{campo} debe declarar `pattern` en el esquema"
    )
    del props[campo]["pattern"]
    return mutado


@pytest.mark.parametrize("tipo", TIPOS)
def test_ejemplo_con_context_id_valida(tipo):
    assert _errores(tipo, _carga(tipo, "example.json")) == []


@pytest.mark.parametrize("tipo", TIPOS)
def test_context_id_es_opcional_en_v1(tipo):
    evento = copy.deepcopy(_carga(tipo, "example.json"))
    del evento["data"]["context_id"]
    assert _errores(tipo, evento) == []


@pytest.mark.parametrize("tipo", TIPOS)
@pytest.mark.parametrize("valor", ["no-es-uuid", "", 7, None])
def test_context_id_que_no_es_uuid_se_rechaza(tipo, valor):
    evento = copy.deepcopy(_carga(tipo, "example.json"))
    evento["data"]["context_id"] = valor
    assert _errores(tipo, evento) != []


@pytest.mark.parametrize("tipo", TIPOS)
@pytest.mark.parametrize("valor", ["no-es-uuid", ""])
def test_context_id_que_no_es_uuid_se_rechaza_sin_format_checker(tipo, valor):
    """Sin FormatChecker, un string mal formado solo lo rechaza el pattern (7 y None los cubre `type`)."""
    evento = copy.deepcopy(_carga(tipo, "example.json"))
    evento["data"]["context_id"] = valor
    assert _errores(tipo, evento, formatos=False) != []


@pytest.mark.parametrize("tipo", TIPOS)
def test_mutacion_sin_pattern_deja_pasar_context_id_mal_formado(tipo):
    """Mutacion: quitar el pattern deja pasar 'no-es-uuid' sin FormatChecker; la prueba anterior la muerde."""
    evento = copy.deepcopy(_carga(tipo, "example.json"))
    evento["data"]["context_id"] = "no-es-uuid"
    mutado = _sin_pattern(_carga(tipo, "v1.json"), "context_id")
    assert _errores(tipo, evento, formatos=False, esquema=mutado) == []


CREDITO = "membresias.credit.consumed"


@pytest.mark.parametrize("formatos", [True, False])
def test_credit_consumed_contact_id_es_opcional(formatos):
    evento = copy.deepcopy(_carga(CREDITO, "example.json"))
    assert "contact_id" in evento["data"], "el ejemplo debe traer data.contact_id"
    del evento["data"]["contact_id"]
    assert _errores(CREDITO, evento, formatos=formatos) == []


def test_credit_consumed_ejemplo_trae_contact_id_uuid():
    evento = _carga(CREDITO, "example.json")
    assert _errores(CREDITO, evento) == []
    assert evento["data"]["contact_id"]


@pytest.mark.parametrize("formatos", [True, False])
@pytest.mark.parametrize("valor", ["no-es-uuid", "", 7, None])
def test_credit_consumed_contact_id_que_no_es_uuid_se_rechaza(valor, formatos):
    evento = copy.deepcopy(_carga(CREDITO, "example.json"))
    evento["data"]["contact_id"] = valor
    assert _errores(CREDITO, evento, formatos=formatos) != []


def test_credit_consumed_contact_id_no_es_requerido():
    data = _carga(CREDITO, "v1.json")["allOf"][1]["properties"]["data"]
    assert "contact_id" not in data["required"]


def test_mutacion_sin_pattern_deja_pasar_contact_id_mal_formado():
    evento = copy.deepcopy(_carga(CREDITO, "example.json"))
    evento["data"]["contact_id"] = "no-es-uuid"
    mutado = _sin_pattern(_carga(CREDITO, "v1.json"), "contact_id")
    assert _errores(CREDITO, evento, formatos=False, esquema=mutado) == []
