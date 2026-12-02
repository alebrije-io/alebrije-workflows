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


def test_el_registro_solo_usa_formatos_con_verificador():
    usados = set()
    for ruta in SCHEMA_DIR_PATH.rglob("*.json"):
        if not ruta.name.endswith(".example.json"):
            usados.update(validador._formatos(json.loads(ruta.read_text())))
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
    assert _mutar_pago(copia, lambda d: d.update(reference_id="no-es-uuid"))


def test_pago_amount_total_numerico_falla(copia):
    assert _mutar_pago(copia, lambda d: d.update(amount_total=1499.0))


def test_pago_reference_type_sin_reference_id_falla(copia):
    assert _mutar_pago(copia, lambda d: d.pop("reference_id"))


def test_pago_amount_total_sin_coins_amount_falla(copia):
    assert _mutar_pago(copia, lambda d: d.pop("coins_amount"))


def test_pago_sin_mutacion_pasa(copia):
    assert _mutar_pago(copia, lambda d: None) == []
