#!/usr/bin/env python3
"""Compila todos los esquemas de event-schemas y valida cada *.example.json contra el suyo.

Mismo contrato que el chequeo de CI (jsonschema, draft-07, $ref por $id resuelto con un
registro local), pero corrible en local porque Actions esta apagado.

Falla (exit 1) si: un esquema no compila, un ejemplo no tiene esquema, un ejemplo no
cumple su esquema, o no se midio nada.

Uso:
    python3 scripts/validar_esquemas_de_eventos.py [directorio_de_esquemas]
"""

from __future__ import annotations

import glob
import json
import os
import sys

from jsonschema import Draft7Validator
from jsonschema.exceptions import SchemaError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA_DIR = os.path.join(REPO_ROOT, "event-schemas")
SUFIJO_EJEMPLO = ".example.json"
SUFIJO_ESQUEMA = ".v1.json"


def _cargar(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def validar(schema_dir: str = SCHEMA_DIR) -> tuple[list[str], dict[str, int]]:
    """Devuelve (errores, conteos). Sin errores = todo compila y todo ejemplo cumple."""
    errores: list[str] = []
    esquemas: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(schema_dir, "*" + SUFIJO_ESQUEMA))):
        esquemas[os.path.basename(path)] = _cargar(path)

    recursos = [
        (doc["$id"], Resource.from_contents(doc, default_specification=DRAFT7))
        for doc in esquemas.values()
        if doc.get("$id")
    ]
    registro = Registry().with_resources(recursos)

    compilados = 0
    rotos: set[str] = set()
    for nombre, doc in esquemas.items():
        try:
            Draft7Validator.check_schema(doc)
            Draft7Validator(doc, registry=registro)
            compilados += 1
        except SchemaError as exc:
            errores.append(f"{nombre}: no compila: {exc.message}")
            rotos.add(nombre)

    ejemplos = sorted(glob.glob(os.path.join(schema_dir, "*" + SUFIJO_EJEMPLO)))
    validados = 0
    for path in ejemplos:
        nombre = os.path.basename(path)
        base = nombre[: -len(SUFIJO_EJEMPLO)]
        esquema = esquemas.get(base + SUFIJO_ESQUEMA)
        if esquema is None:
            errores.append(f"{nombre}: ejemplo sin esquema {base + SUFIJO_ESQUEMA}")
            continue
        if base + SUFIJO_ESQUEMA in rotos:
            errores.append(f"{nombre}: no se valida, su esquema no compila")
            continue
        try:
            doc = _cargar(path)
        except json.JSONDecodeError as exc:
            errores.append(f"{nombre}: JSON invalido: {exc}")
            continue
        fallas = sorted(
            Draft7Validator(esquema, registry=registro).iter_errors(doc),
            key=lambda e: list(e.absolute_path),
        )
        for f in fallas:
            ruta = "/".join(str(p) for p in f.absolute_path) or "<raiz>"
            errores.append(f"{nombre}: {ruta}: {f.message}")
        if not fallas:
            validados += 1

    if not esquemas:
        errores.append("no se encontro ningun esquema: no se midio nada")
    if not ejemplos:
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
