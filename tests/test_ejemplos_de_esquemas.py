"""Prueba local: todos los esquemas compilan y cada *.example.json cumple el suyo.

Reemplaza al chequeo de CI (Actions apagado a proposito). Incluye mutaciones: un ejemplo
con un obligatorio borrado, un ejemplo huerfano y un directorio vacio deben ponerla roja.

Ejecutar:
    python3 -m pytest tests/test_ejemplos_de_esquemas.py -v
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(REPO_ROOT, "event-schemas")

_spec = importlib.util.spec_from_file_location(
    "validar_esquemas_de_eventos",
    os.path.join(REPO_ROOT, "scripts", "validar_esquemas_de_eventos.py"),
)
validador = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validador)

EVENTOS_MOTTAIN = [
    "membresias.membership.activated",
    "membresias.membership.expired",
    "membresias.membership.frozen",
    "membresias.membership.cancelled",
    "membresias.credit.consumed",
    "membresias.credit.low",
    "membresias.payment.sin_servicio",
    "evaluaciones.session.closed",
    "evaluaciones.next_evaluation.scheduled",
    "agenda.class_session.cancelled",
]


@pytest.fixture()
def copia(tmp_path):
    destino = tmp_path / "event-schemas"
    shutil.copytree(SCHEMA_DIR, destino)
    return destino


def test_registro_real_compila_y_valida_sin_errores():
    errores, conteos = validador.validar(SCHEMA_DIR)
    assert errores == []
    assert conteos["compilados"] == conteos["esquemas"] > 0
    assert conteos["validados"] == conteos["ejemplos"] > 0


@pytest.mark.parametrize("tipo", EVENTOS_MOTTAIN)
def test_cada_evento_de_mottain_tiene_ejemplo(tipo):
    assert os.path.exists(os.path.join(SCHEMA_DIR, f"{tipo}.example.json"))


def test_mutacion_obligatorio_borrado_pone_roja_la_prueba(copia):
    ruta = copia / "membresias.membership.expired.example.json"
    doc = json.loads(ruta.read_text())
    del doc["data"]["membership_id"]
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "membresias.membership.expired.example.json" in e and "membership_id" in e
        for e in errores
    )


def test_mutacion_obligatorio_borrado_en_evento_plano(copia):
    ruta = copia / "agenda.class_session.cancelled.example.json"
    doc = json.loads(ruta.read_text())
    del doc["class_session_id"]
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any("class_session_id" in e for e in errores)


def test_ejemplo_sin_esquema_falla(copia):
    (copia / "inventado.evento.nuevo.example.json").write_text("{}")
    errores, _ = validador.validar(str(copia))
    assert any("ejemplo sin esquema" in e for e in errores)


def test_esquema_que_no_compila_falla(copia):
    ruta = copia / "membresias.credit.low.v1.json"
    doc = json.loads(ruta.read_text())
    doc["type"] = "no-es-un-tipo"
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any("membresias.credit.low.v1.json: no compila" in e for e in errores)


def test_directorio_vacio_falla_por_no_medir_nada(tmp_path):
    errores, conteos = validador.validar(str(tmp_path))
    assert conteos["esquemas"] == 0
    assert any("no se midio nada" in e for e in errores)


def test_main_devuelve_1_con_mutacion_y_0_sin_ella(copia):
    assert validador.main(["x", str(copia)]) == 0
    (copia / "huerfano.a.b.example.json").write_text("{}")
    assert validador.main(["x", str(copia)]) == 1
