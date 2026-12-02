"""Los 7 esquemas membresias.* declaran data.context_id y el validador real lo hace cumplir.

Regla (medida en alebrije-mod-membresias-go): todo productor publica por membresias.ConSucursal
(data.context_id = sucursal de la membresia) porque el sobre del outbox.Poller omite context_id;
cadences lo lee. Va OPCIONAL en v1 (README seccion 6: pasar a requerido rompe y pide v2) y con
forma estricta: string/uuid. Las pruebas validan payloads contra el esquema con jsonschema.

Ejecutar:
    python -m pytest tests/test_membresias_context_id_esquema.py -p no:cacheprovider -q --no-cov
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


def _errores(tipo: str, evento: dict) -> list[str]:
    v = Draft7Validator(
        _carga(tipo, "v1.json"), registry=_registry(), format_checker=FormatChecker()
    )
    return [e.message for e in v.iter_errors(evento)]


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
