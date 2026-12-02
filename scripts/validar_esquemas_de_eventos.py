#!/usr/bin/env python3
"""Compila todos los esquemas de event-schemas y valida cada *.example.json contra el suyo.

Mismo contrato que el chequeo de CI (jsonschema, draft-07, $ref por $id resuelto con un
registro local), pero corrible en local porque Actions esta apagado.

Cobertura: TODO esquema versionado del arbol (`*.vN.json`, cualquier N, recursivo; incluye
`planned/`), no solo los *.v1.json de la raiz. Cada ejemplo se empareja con el esquema de su
mismo directorio.

"Compila" significa: pasa check_schema Y cada `$ref` del esquema (de todos, tengan o no
ejemplo) se resuelve contra el registro con base en su `$id`. Un `$ref` colgante es un fallo.

Los `format` se HACEN CUMPLIR (como lo hacen los contratos en Go, AssertFormat=true): el
FormatChecker de jsonschema no trae uuid, date-time ni uri, asi que el validador registra uno
propio con la biblioteca estandar para uuid, date-time, date, email y uri. Un `format` usado
en el registro sin verificador activo es un fallo (nada se salta en silencio).

Si un directorio trae varias versiones del mismo evento, su ejemplo es ambiguo y falla.

Falla (exit 1) si: un esquema no compila o tiene un `$ref` sin resolver, un ejemplo no
tiene esquema, un ejemplo no cumple su esquema, no hay ningun esquema o no hay ningun
ejemplo (no se midio nada).

Uso:
    python3 scripts/validar_esquemas_de_eventos.py [directorio_de_esquemas]
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from datetime import date, datetime
from urllib.parse import urljoin, urlsplit

from jsonschema import Draft7Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT7

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(REPO_ROOT, "event-schemas")
SUFIJO_EJEMPLO = ".example.json"
PATRON_ESQUEMA = re.compile(r"\.v\d+\.json$")
# Palabras clave de draft-07 cuyo valor es un subesquema (o una lista de ellos). Solo se
# recorren estas y las de mapa: draft-07 ignora una palabra clave desconocida (p. ej.
# `x-meta`), asi que un "$ref" dentro de ella no es una referencia. Las de datos (`enum`,
# `const`, `examples`, `default`) quedan fuera por lo mismo; como NOMBRE de una propiedad
# si se recorren (van bajo un mapa).
CLAVES_DE_SUBESQUEMA = frozenset(
    {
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
    }
)
# Base de un esquema sin `$id`: sus `$ref` locales (`#/...`) se resuelven contra si mismo.
BASE_SIN_ID = "urn:alebrije:esquema-sin-id"
# Palabras clave cuyo valor es un mapa nombre -> subesquema: los nombres son libres.
CLAVES_DE_MAPA = frozenset(
    {"properties", "patternProperties", "definitions", "dependencies"}
)


_PATRON_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_PATRON_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# RFC 3339: fecha, T (o t), hora, fracciones opcionales y zona obligatoria (Z o +hh:mm).
_PATRON_FECHA_HORA = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$"
)
_PATRON_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _es_uuid(valor: object) -> bool:
    if not isinstance(valor, str):
        return True  # un format solo aplica a cadenas; el `type` lo juzga aparte
    if not _PATRON_UUID.match(valor):
        return False
    uuid.UUID(valor)
    return True


def _es_fecha(valor: object) -> bool:
    if not isinstance(valor, str):
        return True
    if not _PATRON_FECHA.match(valor):
        return False
    date.fromisoformat(valor)
    return True


def _es_fecha_hora(valor: object) -> bool:
    if not isinstance(valor, str):
        return True
    if not _PATRON_FECHA_HORA.match(valor):
        return False
    # fromisoformat rechaza segundos 60 y horas fuera de rango; la fraccion se recorta a 6.
    texto = re.sub(r"[Zz]$", "+00:00", valor.replace("t", "T"))
    texto = re.sub(r"\.(\d{6})\d+", r".\1", texto)
    datetime.fromisoformat(texto)
    return True


def _es_correo(valor: object) -> bool:
    return not isinstance(valor, str) or bool(_PATRON_CORREO.match(valor))


def _es_uri(valor: object) -> bool:
    if not isinstance(valor, str):
        return True
    if re.search(r"\s", valor):
        return False
    partes = urlsplit(valor)
    return bool(partes.scheme) and bool(partes.netloc)


# format -> verificador. Cada uno lanza ValueError (o devuelve False) si el valor no cumple.
VERIFICADORES_DE_FORMATO = {
    "uuid": _es_uuid,
    "date-time": _es_fecha_hora,
    "date": _es_fecha,
    "email": _es_correo,
    "uri": _es_uri,
}


def _verificador_de_formatos() -> FormatChecker:
    """FormatChecker propio: solo los formatos de VERIFICADORES_DE_FORMATO, todos activos."""
    verificador = FormatChecker(formats=())
    for nombre, funcion in VERIFICADORES_DE_FORMATO.items():
        verificador.checks(nombre, raises=ValueError)(funcion)
    return verificador


def _formatos(esquema: object):
    """Genera cada valor de `format` declarado, recorriendo solo subesquemas."""
    if isinstance(esquema, list):
        for item in esquema:
            yield from _formatos(item)
        return
    if not isinstance(esquema, dict):
        return
    for clave, valor in esquema.items():
        if clave == "format" and isinstance(valor, str):
            yield valor
        elif clave in CLAVES_DE_MAPA and isinstance(valor, dict):
            for sub in valor.values():
                yield from _formatos(sub)
        elif clave in CLAVES_DE_SUBESQUEMA:
            yield from _formatos(valor)


def _cargar(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _refs(esquema: object, base: str = ""):
    """Genera (base, $ref) de cada referencia del esquema, recorriendo solo subesquemas.

    La base cambia con cada `$id` anidado. Solo se recorren las palabras clave de draft-07 que
    llevan subesquemas; un subesquema que se llame `default` o `enum` bajo un mapa si se recorre.
    """
    if isinstance(esquema, list):
        for item in esquema:
            yield from _refs(item, base)
        return
    if not isinstance(esquema, dict):
        return
    if isinstance(esquema.get("$id"), str):
        base = urljoin(base, esquema["$id"])
    for clave, valor in esquema.items():
        if clave == "$ref" and isinstance(valor, str):
            yield base, valor
        elif clave in CLAVES_DE_MAPA and isinstance(valor, dict):
            for sub in valor.values():
                yield from _refs(sub, base)
        elif clave in CLAVES_DE_SUBESQUEMA:
            yield from _refs(valor, base)


def _listar(schema_dir: str) -> tuple[list[str], list[str]]:
    """Rutas relativas (ordenadas) de esquemas versionados y de ejemplos, recursivo."""
    esquemas: list[str] = []
    ejemplos: list[str] = []
    for raiz, _dirs, archivos in os.walk(schema_dir):
        for archivo in archivos:
            rel = os.path.relpath(os.path.join(raiz, archivo), schema_dir)
            if archivo.endswith(SUFIJO_EJEMPLO):
                ejemplos.append(rel)
            elif PATRON_ESQUEMA.search(archivo):
                esquemas.append(rel)
    return sorted(esquemas), sorted(ejemplos)


def _ref_colgantes(doc: dict, registro: Registry) -> list[str]:
    raiz = doc.get("$id")
    if not raiz:
        raiz = BASE_SIN_ID
        registro = registro.with_resource(
            raiz, Resource.from_contents(doc, default_specification=DRAFT7)
        )
    resolvedor = registro.resolver(base_uri=raiz)
    colgantes: list[str] = []
    for base, ref in _refs(doc, raiz):
        try:
            resolvedor.lookup(urljoin(base, ref))
        except Unresolvable:
            colgantes.append(ref)
    return colgantes


def validar(schema_dir: str = SCHEMA_DIR) -> tuple[list[str], dict[str, int]]:
    """Devuelve (errores, conteos). Sin errores = todo compila y todo ejemplo cumple."""
    errores: list[str] = []
    rutas_esquema, rutas_ejemplo = _listar(schema_dir)
    esquemas: dict[str, dict] = {}
    for rel in rutas_esquema:
        esquemas[rel] = _cargar(os.path.join(schema_dir, rel))

    recursos = [
        (doc["$id"], Resource.from_contents(doc, default_specification=DRAFT7))
        for doc in esquemas.values()
        if doc.get("$id")
    ]
    registro = Registry().with_resources(recursos).crawl()

    verificador = _verificador_de_formatos()
    usados: dict[str, str] = {}
    for nombre, doc in esquemas.items():
        for formato in _formatos(doc):
            usados.setdefault(formato, nombre)
    for formato, nombre in sorted(usados.items()):
        if formato not in verificador.checkers:
            errores.append(
                f"{nombre}: format '{formato}' sin verificador activo: no se puede hacer cumplir"
            )

    compilados = 0
    rotos: set[str] = set()
    for nombre, doc in esquemas.items():
        try:
            Draft7Validator.check_schema(doc)
        except SchemaError as exc:
            errores.append(f"{nombre}: no compila: {exc.message}")
            rotos.add(nombre)
            continue
        colgantes = _ref_colgantes(doc, registro)
        for ref in colgantes:
            errores.append(f"{nombre}: no compila: $ref sin resolver: {ref}")
        if colgantes:
            rotos.add(nombre)
        else:
            compilados += 1

    ejemplos = rutas_ejemplo
    validados = 0
    for rel in ejemplos:
        nombre = rel
        base = rel[: -len(SUFIJO_EJEMPLO)]
        candidatos = [
            rel_e for rel_e in esquemas if PATRON_ESQUEMA.sub("", rel_e) == base
        ]
        if not candidatos:
            errores.append(f"{nombre}: ejemplo sin esquema {base}.vN.json")
            continue
        if len(candidatos) > 1:
            errores.append(
                f"{nombre}: ambiguo, varias versiones de su esquema: {sorted(candidatos)}"
            )
            continue
        clave = candidatos[0]
        esquema = esquemas[clave]
        if clave in rotos:
            errores.append(f"{nombre}: no se valida, su esquema no compila")
            continue
        try:
            doc = _cargar(os.path.join(schema_dir, rel))
        except json.JSONDecodeError as exc:
            errores.append(f"{nombre}: JSON invalido: {exc}")
            continue
        fallas = sorted(
            Draft7Validator(
                esquema, registry=registro, format_checker=verificador
            ).iter_errors(doc),
            key=lambda e: list(e.absolute_path),
        )
        for f in fallas:
            ruta = "/".join(str(p) for p in f.absolute_path) or "<raiz>"
            errores.append(f"{nombre}: {ruta}: {f.message}")
        if not fallas:
            validados += 1

    if not esquemas:
        errores.append("no se encontro ningun esquema: no se midio nada")
    if esquemas and not ejemplos:
        errores.append(
            "hay esquemas pero no se encontro ningun ejemplo: no se midio nada"
        )
    elif not ejemplos:
        errores.append("no se encontro ningun ejemplo: no se midio nada")
    conteos = {
        "esquemas": len(esquemas),
        "compilados": compilados,
        "ejemplos": len(ejemplos),
        "validados": validados,
    }
    return errores, conteos


def main(argv: list[str]) -> int:
    directorio = argv[1] if len(argv) > 1 else SCHEMA_DIR
    errores, conteos = validar(directorio)
    for e in errores:
        print(f"FAIL {e}")
    print(
        f"esquemas={conteos['esquemas']} compilados={conteos['compilados']} "
        f"ejemplos={conteos['ejemplos']} validados={conteos['validados']}"
    )
    print("FAIL" if errores else "PASS")
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
