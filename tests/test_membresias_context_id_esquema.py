"""Los 7 esquemas membresias.* declaran data.context_id con su forma exacta.

Regla (medida en alebrije-mod-membresias-go): todo productor publica por membresias.ConSucursal
(data.context_id = sucursal de la membresia, NOT NULL en BD) porque el sobre del outbox.Poller omite
context_id; cadences lo lee (membership_enrollment.ex). Por eso el esquema lo declara string/uuid con
patron y lo exige. Cada regla tiene su mutacion sobre una copia.

Ejecutar:
    python -m pytest tests/test_membresias_context_id_esquema.py -p no:cacheprovider -q --no-cov
"""

from __future__ import annotations

import copy
import json
import os
import re

import pytest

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


def _data(esquema: dict) -> dict:
    return esquema["allOf"][1]["properties"]["data"]


def errores(esquema: dict) -> list[str]:
    data = _data(esquema)
    prop = data.get("properties", {}).get("context_id")
    errs = []
    if prop is None:
        return ["data.context_id no esta declarado"]
    if prop.get("type") != "string":
        errs.append("context_id debe ser type string")
    if prop.get("format") != "uuid":
        errs.append("context_id debe ser format uuid")
    if not re.fullmatch(r"\^\[0-9a-fA-F\]\{8\}(-\[0-9a-fA-F\]\{4\}){3}-\[0-9a-fA-F\]\{12\}\$", prop.get("pattern", "")):
        errs.append("context_id debe traer el pattern de uuid")
    desc = prop.get("description", "")
    for cita in ("ConSucursal", "cadences"):
        if cita not in desc:
            errs.append(f"la descripcion debe citar {cita}")
    if "context_id" not in data.get("required", []):
        errs.append("context_id debe ser requerido (todos los productores lo mandan)")
    return errs


@pytest.mark.parametrize("tipo", TIPOS)
def test_esquema_declara_context_id(tipo):
    assert errores(_carga(tipo, "v1.json")) == []


@pytest.mark.parametrize("tipo", TIPOS)
def test_ejemplo_cumple_el_patron_declarado(tipo):
    esq = _data(_carga(tipo, "v1.json"))["properties"]["context_id"]
    ej = _carga(tipo, "example.json")["data"]["context_id"]
    assert re.fullmatch(esq["pattern"], ej)


@pytest.mark.parametrize("tipo", TIPOS)
def test_mutacion_sin_declarar(tipo):
    esq = copy.deepcopy(_carga(tipo, "v1.json"))
    del _data(esq)["properties"]["context_id"]
    assert errores(esq)


@pytest.mark.parametrize("tipo", TIPOS)
@pytest.mark.parametrize("campo,valor", [("type", "integer"), ("format", "date"), ("pattern", ".*")])
def test_mutacion_forma_distinta(tipo, campo, valor):
    esq = copy.deepcopy(_carga(tipo, "v1.json"))
    _data(esq)["properties"]["context_id"][campo] = valor
    assert errores(esq)


@pytest.mark.parametrize("tipo", TIPOS)
def test_mutacion_no_requerido(tipo):
    esq = copy.deepcopy(_carga(tipo, "v1.json"))
    _data(esq)["required"].remove("context_id")
    assert errores(esq)
