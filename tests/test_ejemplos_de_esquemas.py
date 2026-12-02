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
import pathlib
import re
import shutil

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(REPO_ROOT, "event-schemas")
SCHEMA_DIR_PATH = pathlib.Path(SCHEMA_DIR)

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
    "auth.module.activated",
    "auth.module.deactivated",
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


@pytest.mark.parametrize("tipo", ["auth.module.activated", "auth.module.deactivated"])
def test_mutacion_auth_module_sin_module_id_da_fail(copia, tipo):
    ruta = copia / f"{tipo}.example.json"
    doc = json.loads(ruta.read_text())
    cuerpo = doc["data"] if "data" in doc else doc
    del cuerpo["module_id"]
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(f"{tipo}.example.json" in e and "module_id" in e for e in errores)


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


def test_ref_colgante_en_esquema_sin_ejemplo_falla(copia):
    # Mutante M5: un esquema SIN ejemplo con un $ref roto debe ponerla roja.
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    assert not (copia / "rewards.level.achieved.example.json").exists()
    doc["allOf"][0] = {"$ref": "https://alebrije.io/schemas/no-existe.v1.json"}
    ruta.write_text(json.dumps(doc))
    errores, conteos = validador.validar(str(copia))
    assert any(
        "rewards.level.achieved.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )
    assert conteos["compilados"] < conteos["esquemas"]


def test_ref_local_colgante_falla(copia):
    ruta = copia / "membresias.credit.low.v1.json"
    doc = json.loads(ruta.read_text())
    doc["properties"] = {"x": {"$ref": "#/definitions/no_existe"}}
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "membresias.credit.low.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )


def test_esquemas_sin_ningun_ejemplo_falla(copia):
    # Mutante M4: hay esquemas y cero ejemplos: no se midio nada.
    for ejemplo in copia.glob("*.example.json"):
        ejemplo.unlink()
    errores, conteos = validador.validar(str(copia))
    assert conteos["esquemas"] > 0
    assert conteos["ejemplos"] == 0
    assert any("hay esquemas pero no se encontro ningun ejemplo" in e for e in errores)


def _censo_por_contenido(directorio) -> int:
    """Censo independiente del patron del validador: por contenido, todo json que no es un
    ejemplo y se declara esquema (`$schema`); el `$id` NO se exige (el validador acepta
    esquemas sin el)."""
    total = 0
    for ruta in directorio.rglob("*.json"):
        if ruta.name.endswith(".example.json"):
            continue
        if "$schema" in json.loads(ruta.read_text()):
            total += 1
    return total


def test_el_censo_de_la_prueba_cuenta_un_esquema_sin_id(copia):
    antes = _censo_por_contenido(copia)
    (copia / "sin.id.censo.v1.json").write_text(
        json.dumps(
            {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object"}
        )
    )
    assert "$id" not in json.loads((copia / "sin.id.censo.v1.json").read_text())
    assert _censo_por_contenido(copia) == antes + 1


def test_cubre_esquemas_de_planned_y_versiones_distintas_de_v1(copia):
    _, conteos = validador.validar(str(copia))
    total = _censo_por_contenido(copia)
    assert total > 100
    assert conteos["esquemas"] == total
    assert (copia / "planned" / "rewards.level.achieved.v1.json").exists()
    v2 = copia / "otro.evento.v2.json"
    v2.write_text(
        json.dumps({"$id": "https://x/otro.v2.json", "type": "no-es-un-tipo"})
    )
    errores, conteos2 = validador.validar(str(copia))
    assert conteos2["esquemas"] == total + 1
    assert any("otro.evento.v2.json: no compila" in e for e in errores)


def test_esquema_roto_en_planned_falla(copia):
    ruta = copia / "planned" / "rewards.redemption.confirmed.v1.json"
    doc = json.loads(ruta.read_text())
    doc["type"] = "no-es-un-tipo"
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any("rewards.redemption.confirmed.v1.json: no compila" in e for e in errores)


@pytest.mark.parametrize("nombre", ["default", "enum", "const", "examples", "otro"])
@pytest.mark.parametrize("mapa", ["definitions", "properties"])
def test_ref_colgante_bajo_nombre_de_clave_de_datos_falla(copia, mapa, nombre):
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    doc.setdefault(mapa, {})[nombre] = {
        "$ref": "https://alebrije.io/schemas/no-existe.v1.json"
    }
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "rewards.level.achieved.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )


def test_ref_dentro_de_default_como_dato_no_falla(copia):
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    doc.setdefault("definitions", {})["x"] = {
        "default": {"$ref": "https://alebrije.io/schemas/no-existe.v1.json"}
    }
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert errores == []


def _con_anidado(copia, anidado):
    """Cuelga `anidado` en definitions de un esquema planned y devuelve los errores."""
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    doc.setdefault("definitions", {})["anidado"] = anidado
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    return errores


def test_id_anidado_cambia_la_base_de_sus_ref(copia):
    errores = _con_anidado(
        copia,
        {
            "$id": "https://otro.example/dir/anidado.json",
            "type": "object",
            "properties": {"a": {"$ref": "hermano.json"}},
        },
    )
    assert any("$ref sin resolver: hermano.json" in e for e in errores)


ID_ANIDADO = "https://alebrije.io/schemas/otro/anidado.json"


def test_id_anidado_resuelve_ref_solo_con_la_base_anidada(copia):
    # Mata el mutante que ignora el $id anidado (base raiz): contra la raiz
    # `../rewards...` saldria de https://alebrije.io/schemas/ y quedaria colgante; contra la
    # base anidada (.../schemas/otro/) cae en un esquema real del registro.
    errores = _con_anidado(
        copia,
        {
            "$id": ID_ANIDADO,
            "type": "object",
            "properties": {"a": {"$ref": "../rewards.redemption.confirmed.v1.json"}},
        },
    )
    assert errores == []


def test_id_anidado_deja_colgante_el_ref_que_solo_cuelga_con_su_base(copia):
    # Direccion contraria: el mismo nombre resuelve contra la raiz, pero con la base
    # anidada apunta a .../otro/rewards... que no existe.
    errores = _con_anidado(
        copia,
        {
            "$id": ID_ANIDADO,
            "type": "object",
            "properties": {"a": {"$ref": "rewards.redemption.confirmed.v1.json"}},
        },
    )
    assert any(
        "rewards.level.achieved.v1.json" in e
        and "$ref sin resolver: rewards.redemption.confirmed.v1.json" in e
        for e in errores
    )


def test_esquema_sin_id_resuelve_sus_ref_locales_contra_si_mismo(copia):
    (copia / "sin.id.evento.v1.json").write_text(
        json.dumps(
            {
                "type": "object",
                "definitions": {"s": {"type": "string"}},
                "properties": {"a": {"$ref": "#/definitions/s"}},
            }
        )
    )
    errores, _ = validador.validar(str(copia))
    assert errores == []


def test_esquema_sin_id_con_ref_local_colgante_falla(copia):
    (copia / "sin.id.evento.v1.json").write_text(
        json.dumps(
            {"type": "object", "properties": {"a": {"$ref": "#/definitions/no"}}}
        )
    )
    errores, _ = validador.validar(str(copia))
    assert any(
        "sin.id.evento.v1.json" in e and "$ref sin resolver: #/definitions/no" in e
        for e in errores
    )


def test_palabra_clave_desconocida_no_se_recorre_pero_una_conocida_si(copia):
    # draft-07 ignora `x-meta`: un $ref ahi no es referencia. Control positivo: el mismo
    # $ref colgante bajo `not` (palabra clave de subesquema) si se reporta.
    colgante = {"$ref": "https://alebrije.io/schemas/no-existe.v1.json"}
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    doc["x-meta"] = {"nota": colgante}
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert errores == []
    doc["not"] = colgante
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "rewards.level.achieved.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )


def test_dos_versiones_del_mismo_evento_hacen_ambiguo_el_ejemplo(copia):
    origen = copia / "membresias.credit.low.v1.json"
    doc = json.loads(origen.read_text())
    doc["$id"] = doc["$id"].replace(".v1.", ".v2.")
    (copia / "membresias.credit.low.v2.json").write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "membresias.credit.low.example.json" in e and "ambiguo" in e for e in errores
    )


# Lista literal (no importada del validador): si alguien quita una clave del validador, la
# parametrizada de abajo la sigue exigiendo y muere.
CLAVES_DE_SUBESQUEMA_ESPERADAS = [
    "additionalItems",
    "additionalProperties",
    "allOf",
    "anyOf",
    "contains",
    "else",
    "if",
    "items",
    "not",
    "oneOf",
    "propertyNames",
    "then",
]
CLAVES_DE_LISTA = {"allOf", "anyOf", "oneOf"}
CLAVES_DE_MAPA_ESPERADAS = [
    "properties",
    "patternProperties",
    "definitions",
    "dependencies",
]
COLGANTE = {"$ref": "https://alebrije.io/schemas/no-existe.v1.json"}


def test_las_claves_del_validador_son_exactamente_las_esperadas():
    assert sorted(validador.CLAVES_DE_SUBESQUEMA) == CLAVES_DE_SUBESQUEMA_ESPERADAS
    assert sorted(validador.CLAVES_DE_MAPA) == sorted(CLAVES_DE_MAPA_ESPERADAS)


def _errores_con_clave(copia, clave, valor):
    ruta = copia / "planned" / "rewards.level.achieved.v1.json"
    doc = json.loads(ruta.read_text())
    doc[clave] = valor
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    return errores


@pytest.mark.parametrize("clave", CLAVES_DE_SUBESQUEMA_ESPERADAS)
def test_ref_colgante_bajo_cada_clave_de_subesquema_falla(copia, clave):
    valor = [COLGANTE] if clave in CLAVES_DE_LISTA else COLGANTE
    errores = _errores_con_clave(copia, clave, valor)
    assert any(
        "rewards.level.achieved.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )


@pytest.mark.parametrize("clave", CLAVES_DE_MAPA_ESPERADAS)
def test_ref_colgante_bajo_cada_clave_de_mapa_falla(copia, clave):
    errores = _errores_con_clave(copia, clave, {"nombre_libre": COLGANTE})
    assert any(
        "rewards.level.achieved.v1.json" in e and "$ref sin resolver" in e
        for e in errores
    )


def test_el_censo_cuenta_un_esquema_sin_id(copia):
    _, antes = validador.validar(str(copia))
    (copia / "sin.id.censo.v1.json").write_text(
        json.dumps(
            {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object"}
        )
    )
    errores, despues = validador.validar(str(copia))
    assert errores == []
    assert despues["esquemas"] == antes["esquemas"] + 1


# ---------------------------------------------------------------------------
# format: cada uno se HACE CUMPLIR (como en Go con AssertFormat=true).
# ---------------------------------------------------------------------------
FORMATOS = {
    # format -> (valor valido, valor invalido)
    "uuid": ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31", "no-es-un-uuid"),
    "date-time": ("2026-06-18T15:42:07Z", "ayer por la tarde"),
    "date": ("2026-06-18", "2026-13-45"),
    "email": ("ana@ejemplo.mx", "ana-sin-arroba"),
    "uri": ("https://alebrije.io/x", "sin esquema ni host"),
}


def _validar_formato(formato, valor):
    esquema = {"type": "string", "format": formato}
    checker = validador._verificador_de_formatos()
    v = validador.Draft7Validator(esquema, format_checker=checker)
    return list(v.iter_errors(valor))


@pytest.mark.parametrize("formato", sorted(FORMATOS))
def test_format_valido_pasa(formato):
    assert _validar_formato(formato, FORMATOS[formato][0]) == []


@pytest.mark.parametrize("formato", sorted(FORMATOS))
def test_format_invalido_falla(formato):
    assert _validar_formato(formato, FORMATOS[formato][1]) != []


@pytest.mark.parametrize(
    "valor",
    [
        "2026-06-18T15:42:07",
        "2026-06-18",
        "2026-06-18T25:00:00Z",
        "2026-02-30T10:00:00Z",
    ],
)
def test_date_time_exige_zona_y_valores_reales(valor):
    assert _validar_formato("date-time", valor) != []


@pytest.mark.parametrize(
    "valor", ["2026-06-18T15:42:07Z", "2026-06-18T15:42:07.123456789+02:00"]
)
def test_date_time_acepta_rfc3339(valor):
    assert _validar_formato("date-time", valor) == []


_CLAVES_DE_DATOS = {"enum", "const", "default", "examples"}


def _formats_del_nodo(nodo):
    """Recorrido PROPIO e independiente del validador: visita todo dict y lista del JSON.

    Un `format` es una clave con valor cadena (una propiedad llamada `format` lleva un dict),
    salvo bajo las claves de datos (`enum`, `const`, `default`, `examples`).
    """
    if isinstance(nodo, list):
        for item in nodo:
            yield from _formats_del_nodo(item)
    elif isinstance(nodo, dict):
        for clave, valor in nodo.items():
            if clave in _CLAVES_DE_DATOS:
                continue
            if clave == "format" and isinstance(valor, str):
                yield valor
            else:
                yield from _formats_del_nodo(valor)


def test_el_censo_propio_distingue_format_de_propiedad_y_de_dato():
    esquema = {
        "properties": {"format": {"type": "string"}, "x": {"format": "uuid"}},
        "default": {"format": "ipv9"},
        "enum": [{"format": "ipv9"}],
    }
    assert sorted(_formats_del_nodo(esquema)) == ["uuid"]


def test_el_registro_solo_usa_formatos_con_verificador():
    usados = set()
    for ruta in SCHEMA_DIR_PATH.rglob("*.json"):
        if not ruta.name.endswith(".example.json"):
            usados.update(_formats_del_nodo(json.loads(ruta.read_text())))
    assert usados  # el registro declara formats: si no, el censo no midio nada
    assert usados <= set(validador.VERIFICADORES_DE_FORMATO)
    assert usados == set(FORMATOS)


def test_format_sin_verificador_hace_fallar_el_validador(copia):
    ruta = copia / "membresias.credit.low.v1.json"
    doc = json.loads(ruta.read_text())
    doc.setdefault("definitions", {})["x"] = {"type": "string", "format": "ipv9"}
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "membresias.credit.low.v1.json" in e and "format 'ipv9' sin verificador" in e
        for e in errores
    )


def test_format_invalido_en_un_ejemplo_real_falla(copia):
    ruta = copia / "payments.payment.completed.example.json"
    doc = json.loads(ruta.read_text())
    doc["data"]["payment_id"] = "no-es-uuid"
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    assert any(
        "payments.payment.completed.example.json" in e and "payment_id" in e
        for e in errores
    )


def test_mutacion_sin_format_checker_pone_roja_la_prueba(copia, monkeypatch):
    """Quitar el format_checker del validador deja pasar el uuid invalido: la prueba lo ve."""
    ruta = copia / "payments.payment.completed.example.json"
    doc = json.loads(ruta.read_text())
    doc["data"]["payment_id"] = "no-es-uuid"
    ruta.write_text(json.dumps(doc))
    real = validador.Draft7Validator

    def sin_checker(*args, format_checker=None, **kwargs):
        return real(*args, **kwargs)

    sin_checker.check_schema = real.check_schema
    monkeypatch.setattr(validador, "Draft7Validator", sin_checker)
    errores, _ = validador.validar(str(copia))
    assert errores == []  # la mutacion deja pasar el invalido...
    monkeypatch.setattr(validador, "Draft7Validator", real)
    errores, _ = validador.validar(str(copia))
    assert errores != []  # ...y el validador real lo atrapa


# ---------------------------------------------------------------------------
# payments.payment.completed: las 4 mutaciones del ejemplo del cobro mixto.
# ---------------------------------------------------------------------------
def _mutar_pago(copia, mutar):
    ruta = copia / "payments.payment.completed.example.json"
    doc = json.loads(ruta.read_text())
    mutar(doc["data"])
    ruta.write_text(json.dumps(doc))
    errores, _ = validador.validar(str(copia))
    return [e for e in errores if "payments.payment.completed.example.json" in e]


def test_pago_reference_id_no_uuid_falla(copia):
    errores = _mutar_pago(copia, lambda d: d.update(reference_id="no-es-uuid"))
    assert any(
        "data/reference_id" in e and "'no-es-uuid' is not a 'uuid'" in e
        for e in errores
    )


def test_pago_amount_total_numerico_falla(copia):
    errores = _mutar_pago(copia, lambda d: d.update(amount_total=1499.0))
    assert any(
        "data/amount_total" in e and "1499.0 is not of type 'string'" in e
        for e in errores
    )


def test_pago_reference_type_sin_reference_id_falla(copia):
    errores = _mutar_pago(copia, lambda d: d.pop("reference_id"))
    assert any(
        "'reference_id' is a dependency of 'reference_type'" in e for e in errores
    )


def test_pago_amount_total_sin_coins_amount_falla(copia):
    errores = _mutar_pago(copia, lambda d: d.pop("coins_amount"))
    assert any("'coins_amount' is a dependency of 'amount_total'" in e for e in errores)


def test_pago_sin_mutacion_pasa(copia):
    assert _mutar_pago(copia, lambda d: None) == []


# ---------------------------------------------------------------------------
# Paridad con Go: cada borde exige el MISMO veredicto que santhosh-tekuri/jsonschema v5.3.1
# con AssertFormat=true (el de los contratos en Go). Los veredictos se midieron corriendo ese
# validador sobre cada valor; no se derivaron a mano. Diferencia conocida entre versiones de
# net/url de Go 1.26 (el de los contratos del fleet: alebrije-common-go/go.mod dice go 1.26.10):
# un `[` solo vale al inicio del host y lo de dentro debe ser una IPv6 sin zona.
# ---------------------------------------------------------------------------
VEREDICTOS_DE_GO = {
    "date-time": [
        ("2026-06-18T15:42:07Z", True),
        ("2026-06-18T15:42:07+05:99", False),
        ("2026-06-18T15:42:07-00:60", False),
        ("2026-06-18T15:42:07+05:60", False),
        ("2026-06-18T23:59:60Z", True),
        ("2026-06-18T15:59:60Z", False),
        ("2026-06-18T23:59:60+00:00", True),
        ("2026-06-18T00:59:60+01:00", True),
        ("2026-06-18T23:58:60Z", False),
        ("2026-06-18T15:42:07.Z", False),
        ("2026-06-18T15:42:07.123456789Z", True),
        ("2026-06-18T+1:42:07Z", True),
        ("2026-06-18T15:+2:07Z", True),
        ("2026-06-18T15:42:+7Z", True),
        ("2026-06-18T15:42:07+05:+0", True),
        ("2026-06-18T15:42:07+0+:30", False),
        ("2026-06-18t15:42:07z", True),
        ("2026-06-18T15:42:07", False),
        ("2026-06-18T15:42:07+24:00", False),
        ("2026-06-18T15:42:07+05:3", False),
        ("2026-06-18T15:42:07 Z", False),
        ("2026-06-18 15:42:07Z", False),
        ("2026-02-29T10:00:00Z", False),
        ("2024-02-29T10:00:00Z", True),
        ("0000-01-01T00:00:00Z", True),
        ("2026-06-18T24:00:00Z", False),
        ("2026-06-18T15:60:00Z", False),
        ("2026-06-18T15:42:61Z", False),
        ("2026-06-18T15:42:07\n", False),
    ],
    "date": [
        ("2026-06-18", True),
        ("0000-01-01", True),
        ("2024-02-29", True),
        ("2026-02-29", False),
        ("2026-13-01", False),
        ("2026-00-10", False),
        ("2026-06-31", False),
        ("2026-06-18\n", False),
        ("２０２６-06-18", False),
        ("2026-6-18", False),
    ],
    "email": [
        ("ana@ejemplo.mx", True),
        ("a@b", True),
        ("a..b@c.d", False),
        (".a@b.c", False),
        ("a.@b.c", False),
        ("a@b.", False),
        ("a@[1.2.3.4]", True),
        ("a@[IPv6:::1]", True),
        ("a@[1.2.3]", False),
        ("a@b.-c", True),
        ("a@b.c-", False),
        ("a@b.-c-", False),
        ("a@[1.2.3.04]", False),
        ("a@[01.2.3.4]", False),
        ("a@[1.2.3.00]", True),
        ('"a b"@c.d', True),
        (" a@b.c", True),
        ("a@b.c ", False),
        ("a@-b.c", False),
        ("a@b-.c", False),
        ("", False),
        ("a b@c.d", False),
        ("a@@b.c", False),
        ("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa@b.c", True),
        (
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa@b.c",
            False,
        ),
        ("a@bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.c", False),
        ("ñ@b.c", True),
        ("a@ñ.c", False),
        ("a@b.c\n", False),
        ('""@b.c', False),
        ('"\x01"@b.c', False),
        ('"\x7f"@b.c', False),
        ('"\x00"@b.c', False),
        ('"\\\x01"@b.c', False),
        ('"\\\r"@b.c', False),
        ('"a\nb"@c.d', False),
        ('"a"b"@c.d', False),
        ('"a@b.c', False),
        ('"a\tb"@c.d', True),
        ('"ñ"@b.c', True),
        ('"a\\"b"@c.d', True),
        ('"\\ "@b.c', True),
        ('" "@b.c', True),
        ('"a\\\\b"@c.d', True),
    ],
    "uri": [
        ("https://alebrije.io/x", True),
        ("mailto:a@b.c", True),
        ("urn:isbn:123", True),
        ("http://", True),
        ("http:", True),
        ("//a.b/c", False),
        ("/x", False),
        ("a.b/c", False),
        ("1http://a", False),
        ("http://a b", False),
        ("http://[::1]:80/x", True),
        ("http://::1/x", False),
        ("http://a:x/", False),
        ("http://a:80/", True),
        ("http://a/%zz", False),
        ("http://a/#%zz", False),
        ("http://a/#\x01", True),
        ("http://a/\x01", False),
        ("http://%41/", False),
        ("http://a%C3%B1/", True),
        ("x:y z", True),
        ("https://u:p@h/", True),
        ("https://u@p@h/", True),
        ("http://[fe80::1%25eth0]/", False),
        ("http://a%25b/", True),
        ("http://a%25/", True),
        ("http://%25/", True),
        ("http://a%C3%B1%25/", True),
        ("http://a%2f/", False),
        ("http://a%20b/", False),
        ("http://a%24/", False),
        ("http://a%26/", False),
        ("http://[a%25b]/", False),
        ("http://[abc]/", False),
        ("http://[]/", False),
        ("http://[1.2.3.4]/", False),
        ("http://[v1.x]/", False),
        ("http://a[b/", False),
        ("http://a[", False),
        ("http://@a[b", False),
        ("http://a b@h/", False),
        ("http://[x@h/", False),
        ("http://a@h/", True),
        ("htp://%25[b", False),
        ("http://[1]:/x?#z", False),
        ("http://[::1]:/x", True),
        ("http://[::1]x/", False),
        ("http://[::1", False),
        ("http://[[::1]/", False),
        ("http://[::1]]/", False),
        ("http://a]/", True),
        ("http://[::ffff:1.2.3.4]/", True),
        ("http://[::1%25]/", False),
        ("http://[::%251]:8/", False),
        ("http://[1:2:3:4:5:6:7:8]/", True),
        ("http://[1::2::3]/", False),
        ("http://[::01.2.3.4]/", False),
        ("ftp://a:b:80/", False),
        ("ftp://a:b/", False),
        ("postgres://h1:5432,h2:5432/db", False),
        ("http://a:b:80/", False),
        ("x://a:b:c/", False),
        ("x://a:1:2/", False),
    ],
    "uuid": [
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31", True),
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31\n", False),
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d3", False),
        ("urn:2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31", False),
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31-", False),
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31}", False),
        ("{2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31}", False),
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31 ", False),
        ("-2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31", False),
        # Sin guiones: se arma desde el UUID con guiones para que no sea un literal hex de alta entropia.
        ("2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31".replace("-", ""), False),
    ],
}

BORDES = [
    (formato, valor, esperado)
    for formato, casos in sorted(VEREDICTOS_DE_GO.items())
    for valor, esperado in casos
]


def _veredicto(formato, valor):
    return _validar_formato(formato, valor) == []


@pytest.mark.parametrize(
    ("formato", "valor", "esperado"),
    BORDES,
    ids=[f"{f}-{i}" for i, (f, _, _) in enumerate(BORDES)],
)
def test_format_da_el_mismo_veredicto_que_go(formato, valor, esperado):
    assert _veredicto(formato, valor) is esperado, (formato, valor)


# Verificadores laxos de antes (mutacion de cada uno): la tabla debe ponerse roja con ellos.
def _lax_fecha_hora(valor):
    import re
    from datetime import datetime

    if not re.match(
        r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$", valor
    ):
        return False
    texto = re.sub(r"[Zz]$", "+00:00", valor.replace("t", "T"))
    try:
        datetime.fromisoformat(re.sub(r"\.(\d{6})\d+", r".\1", texto))
    except ValueError:
        return False
    return True


def _lax_fecha(valor):
    import re
    from datetime import date

    if not re.match(r"^\d{4}-\d{2}-\d{2}$", valor):
        return False
    try:
        date.fromisoformat(valor)
    except ValueError:
        return False
    return True


def _lax_correo(valor):
    import re

    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", valor))


def _lax_uri(valor):
    import re
    from urllib.parse import urlsplit

    if re.search(r"\s", valor):
        return False
    try:
        partes = urlsplit(valor)
    except (
        ValueError
    ):  # urlsplit lanza ValueError con un host entre corchetes que no es IP
        return False
    return bool(partes.scheme) and bool(partes.netloc)


def _lax_uuid(valor):
    """Mutacion: un verificador de uuid que acepta todo (el format no se hace cumplir)."""
    return True


LAXOS = {
    "date-time": _lax_fecha_hora,
    "date": _lax_fecha,
    "email": _lax_correo,
    "uri": _lax_uri,
    "uuid": _lax_uuid,
}


def test_hay_un_verificador_laxo_por_cada_format_de_la_tabla():
    assert set(LAXOS) == set(VEREDICTOS_DE_GO) == set(FORMATOS)


@pytest.mark.parametrize("formato", sorted(LAXOS))
def test_mutacion_verificador_laxo_rompe_la_paridad_con_go(formato, monkeypatch):
    """Con el verificador de antes la tabla de Go falla: la prueba de paridad no es hueca."""
    asumidos = {valor: esperado for valor, esperado in VEREDICTOS_DE_GO[formato]}
    # Con el verificador REAL, ningun borde difiere.
    real = validador.VERIFICADORES_DE_FORMATO[formato]
    assert [v for v, e in asumidos.items() if bool(real(v)) is not e] == []
    monkeypatch.setitem(validador.VERIFICADORES_DE_FORMATO, formato, LAXOS[formato])
    laxo = validador.VERIFICADORES_DE_FORMATO[formato]
    difieren = [v for v, e in asumidos.items() if bool(laxo(v)) is not e]
    assert difieren, f"el verificador laxo de {formato} pasa toda la tabla de Go"
    assert [v for v in difieren if _veredicto(formato, v) == asumidos[v]] == []


def test_los_bordes_medidos_del_juez_fallan_con_el_laxo_y_pasan_con_el_real():
    for valor in (
        "2026-06-18T15:42:07+05:99",
        "2026-06-18T15:42:07-00:60",
        "2026-06-18T15:42:07+05:60",
    ):
        assert _lax_fecha_hora(valor) is True  # el hueco medido
        assert _veredicto("date-time", valor) is False
    assert _lax_uri("mailto:a@b.c") is False and _veredicto("uri", "mailto:a@b.c")
    assert _lax_uri("urn:isbn:123") is False and _veredicto("uri", "urn:isbn:123")
    assert _lax_fecha_hora("2026-06-18T23:59:60Z") is False
    assert _veredicto("date-time", "2026-06-18T23:59:60Z")
    assert _lax_correo("a@b") is False and _veredicto("email", "a@b")
    assert _lax_correo("a..b@c.d") is True and not _veredicto("email", "a..b@c.d")


def test_mutacion_citada_laxa_de_antes_rompe_la_paridad_de_email(monkeypatch):
    """Con la regex citada de antes (acepta vacia, control y `\\` + control) la tabla falla."""
    import re

    monkeypatch.setattr(
        validador, "_PARTE_LOCAL_CITADA", re.compile(r'"(?:[^"\\\r\n]|\\.)*"')
    )
    difieren = [
        v
        for v, e in VEREDICTOS_DE_GO["email"]
        if bool(validador._es_correo(v)) is not e
    ]
    assert set(difieren) >= {'""@b.c', '"\x01"@b.c', '"\x7f"@b.c', '"\\\x01"@b.c'}


def _veredicto_del_verificador(verificador, valor):
    """Un verificador que lanza ValueError rechaza el valor (el contrato de FormatChecker)."""
    try:
        return bool(verificador(valor))
    except ValueError:
        return False


def _difieren_de_go(formato, verificador):
    return {
        v
        for v, e in VEREDICTOS_DE_GO[formato]
        if _veredicto_del_verificador(verificador, v) is not e
    }


def test_mutacion_sin_la_exencion_de_percent25_rompe_la_paridad_de_uri(monkeypatch):
    """Sin la exencion de %25 (RFC 6874) el verificador rechaza URIs que Go acepta."""
    original = validador._host_desescapable

    def _sin_exencion(host):
        decodificados = re.findall(r"%([0-9A-Fa-f]{2})", host)
        return original(host) and all(int(h, 16) >= 0x80 for h in decodificados)

    monkeypatch.setattr(validador, "_host_desescapable", _sin_exencion)
    difieren = _difieren_de_go("uri", validador._es_uri)
    assert difieren >= {"http://a%25b/", "http://a%25/", "http://%25/"}


def test_mutacion_corchetes_como_go_1_23_rompe_la_paridad_de_uri(monkeypatch):
    """Un `[` en mitad del host o un corchete sin IPv6 (lo que aceptaba Go 1.23) no vale en 1.26."""

    def _permisivo(host):
        if host.startswith("["):
            cierre = host.rfind("]")
            if cierre == -1 or not validador._puerto_opcional(host[cierre + 1 :]):
                return False
            dentro = host[1:cierre]
            return ":" not in dentro or validador._es_ipv6(dentro)
        return True

    monkeypatch.setattr(validador, "_host_de_uri_valido", _permisivo)
    difieren = _difieren_de_go("uri", validador._es_uri)
    assert difieren >= {
        "http://[a%25b]/",
        "http://[abc]/",
        "http://[]/",
        "http://[1.2.3.4]/",
        "http://[v1.x]/",
        "http://a[b/",
        "http://a[",
        "http://@a[b",
        "htp://%25[b",
        "http://[1]:/x?#z",
    }


def test_mutacion_dos_puntos_fuera_de_corchetes_rompe_la_paridad_de_uri(monkeypatch):
    """Un host `a:b` sin corchetes falla en urlParse de Go en cualquier esquema, no solo en http."""
    original = validador._host_de_uri_valido

    def _puerto_tras_el_ultimo(host):
        if "[" in host:
            return original(host)
        i = host.rfind(":")
        return i == -1 or validador._puerto_opcional(host[i:])

    monkeypatch.setattr(validador, "_host_de_uri_valido", _puerto_tras_el_ultimo)
    difieren = _difieren_de_go("uri", validador._es_uri)
    assert difieren >= {
        "ftp://a:b:80/",
        "postgres://h1:5432,h2:5432/db",
        "x://a:1:2/",
    }


def test_mutacion_uuid_con_match_en_vez_de_fullmatch_rompe_la_paridad(monkeypatch):
    """`match` deja pasar un guion o una llave al final, que uuid.UUID ignora y Go rechaza."""
    patron = validador._PATRON_UUID

    class _ConMatch:
        def fullmatch(self, valor):
            return patron.match(valor)

    monkeypatch.setattr(validador, "_PATRON_UUID", _ConMatch())
    difieren = _difieren_de_go("uuid", validador._es_uuid)
    assert difieren >= {
        "2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31-",
        "2f1c4e88-3a6b-4d52-9c10-7e5a9b6f2d31}",
    }
