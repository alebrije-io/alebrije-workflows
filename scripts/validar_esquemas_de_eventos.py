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

import ipaddress
import json
import os
import re
import sys
import uuid
from urllib.parse import urljoin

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
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_PATRON_FECHA = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
# Los formats siguen la semantica de santhosh-tekuri/jsonschema v5.3.1 (format.go), el
# validador de los contratos en Go con AssertFormat=true: un valor que Go rechaza aqui falla
# y uno que Go acepta aqui pasa. Los comentarios citan la funcion de Go que se replica.
_ENTERO_DE_GO = re.compile(r"[+-]?[0-9]+")  # strconv.Atoi acepta un signo opcional


def _es_uuid(valor: object) -> bool:
    if not isinstance(valor, str):
        return True  # un format solo aplica a cadenas; el `type` lo juzga aparte
    if not _PATRON_UUID.fullmatch(valor):
        return False
    uuid.UUID(valor)
    return True


def _dias_del_mes(anio: int, mes: int) -> int:
    if mes == 2:
        bisiesto = anio % 4 == 0 and (anio % 100 != 0 or anio % 400 == 0)
        return 29 if bisiesto else 28
    return 30 if mes in (4, 6, 9, 11) else 31


def _es_fecha(valor: object) -> bool:
    """isDate: time.Parse("2006-01-02"); el anio 0000 es valido en Go (no en datetime.date)."""
    if not isinstance(valor, str):
        return True
    m = _PATRON_FECHA.fullmatch(valor)
    if not m:
        return False
    anio, mes, dia = (int(g) for g in m.groups())
    return 1 <= mes <= 12 and 1 <= dia <= _dias_del_mes(anio, mes)


def _entero_en_rango(texto: str, minimo: int, maximo: int) -> int | None:
    """isInRange de Go: strconv.Atoi (con su signo opcional) y limites inclusivos."""
    if not _ENTERO_DE_GO.fullmatch(texto):
        return None
    n = int(texto)
    return n if minimo <= n <= maximo else None


def _es_hora(texto: str) -> bool:
    """isTime: hh:mm:ss[.frac](Z|+hh:mm), minutos 00-59 tambien en el desfase.

    El segundo 60 (intercalar) solo vale si, pasado a UTC con el desfase, son las 23:59.
    """
    if len(texto) < 9 or texto[2] != ":" or texto[5] != ":":
        return False
    h = _entero_en_rango(texto[0:2], 0, 23)
    m = _entero_en_rango(texto[3:5], 0, 59)
    s = _entero_en_rango(texto[6:8], 0, 60)
    if h is None or m is None or s is None:
        return False
    resto = texto[8:]
    if resto[0] == ".":
        resto = resto[1:]
        digitos = len(resto) - len(resto.lstrip("0123456789"))
        if digitos == 0:
            return False
        resto = resto[digitos:]
    if not resto:
        return False
    if resto[0] in "zZ":
        if len(resto) != 1:
            return False
    else:
        if len(resto) != 6 or resto[3] != ":" or resto[0] not in "+-":
            return False
        signo = -1 if resto[0] == "+" else 1
        zh = _entero_en_rango(resto[1:3], 0, 23)
        zm = _entero_en_rango(resto[4:6], 0, 59)
        if zh is None or zm is None:
            return False
        hm = (h * 60 + m) + signo * (zh * 60 + zm)
        if hm < 0:
            hm += 24 * 60
        h, m = hm // 60, hm % 60
    return s != 60 or (h == 23 and m == 59)


def _es_fecha_hora(valor: object) -> bool:
    """isDateTime: >= 20 bytes, T/t en la posicion 10, fecha y hora validas por separado."""
    if not isinstance(valor, str):
        return True
    crudo = valor.encode("utf-8")
    if len(crudo) < 20 or crudo[10:11] not in (b"T", b"t"):
        return False
    if not valor.isascii():
        return (
            False  # Go cortaria por bytes; un caracter no ASCII nunca es fecha ni hora
        )
    return _es_fecha(valor[:10]) and _es_hora(valor[11:])


def _es_nombre_de_host(valor: str) -> bool:
    """isHostname de Go (RFC 1123): etiquetas de 1 a 63 sin guion al borde; no exige un punto."""
    valor = valor.removesuffix(".")
    if len(valor.encode("utf-8")) > 253:
        return False
    for etiqueta in valor.split("."):
        if not 1 <= len(etiqueta.encode("utf-8")) <= 63:
            return False
        if valor[0] == "-" or etiqueta[-1] == "-":
            return False
        if not re.fullmatch(r"[a-zA-Z0-9-]+", etiqueta):
            return False
    return True


def _es_ipv4(valor: str) -> bool:
    grupos = valor.split(".")
    if len(grupos) != 4:
        return False
    for g in grupos:
        n = _entero_en_rango(g, 0, 255)
        if n is None or (n != 0 and g[0] == "0"):
            return False
    return True


def _es_ipv6(valor: str) -> bool:
    if ":" not in valor:
        return False
    try:
        ipaddress.IPv6Address(valor.split("%", 1)[0] if "%" in valor else valor)
    except ValueError:
        return False
    return "%" not in valor  # net.ParseIP no acepta zona


_ATEXT = re.compile(r"[A-Za-z0-9!#$%&'*+\-/=?^_`{|}~\u0080-\U0010ffff]+")
# consumeQuotedString de net/mail: dentro de las comillas solo qtext (VCHAR sin `"` ni `\`),
# espacio/tab o multibyte; tras `\` solo VCHAR, espacio/tab o multibyte; y la cadena vacia
# se rechaza (`""@b.c`).
_PARTE_LOCAL_CITADA = re.compile(
    r'"(?:[!#-\[\]-~ \t\u0080-\U0010ffff]|\\[!-~ \t\u0080-\U0010ffff])+"'
)


def _es_correo(valor: object) -> bool:
    """isEmail: <= 254 bytes, local <= 64, dominio = nombre de host o [IP], local RFC 5322.

    Se separa en la ULTIMA arroba. El dominio no necesita punto (`a@b` pasa en Go); la parte
    local es un dot-atom (sin puntos al borde ni dobles) o una cadena entre comillas.
    """
    if not isinstance(valor, str):
        return True
    if len(valor.encode("utf-8")) > 254 or "@" not in valor:
        return False
    local, _, dominio = valor.rpartition("@")
    if len(local.encode("utf-8")) > 64:
        return False
    if len(dominio) >= 2 and dominio[0] == "[" and dominio[-1] == "]":
        ip = dominio[1:-1]
        if ip.startswith("IPv6:"):
            return _es_ipv6(ip.removeprefix("IPv6:"))
        return _es_ipv4(ip)
    if not _es_nombre_de_host(dominio):
        return False
    if dominio.endswith("."):
        return False  # el analizador de direcciones de Go no admite el punto final
    local = local.lstrip(" \t")  # solo el espacio inicial (CFWS); el final no
    if _PARTE_LOCAL_CITADA.fullmatch(local):
        return True
    return all(_ATEXT.fullmatch(parte) for parte in local.split("."))


_ESQUEMA_DE_URI = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*):")
_ESCAPE_VALIDO = re.compile(r"%(?![0-9A-Fa-f]{2})")
_INFO_DE_USUARIO = re.compile(r"[A-Za-z0-9\-._~!$&'()*+,;=:%@]*")


def _escapes_validos(texto: str) -> bool:
    return _ESCAPE_VALIDO.search(texto) is None


def _puerto_opcional(texto: str) -> bool:
    """validOptionalPort de net/url: vacio, o ':' seguido solo de digitos."""
    if texto == "":
        return True
    resto = texto[1:]
    return texto[0] == ":" and (resto == "" or (resto.isascii() and resto.isdigit()))


_HEX = frozenset(b"0123456789abcdefABCDEF")
_PERMITIDOS_EN_HOST = frozenset(
    b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    b"!$&'()*+,;=:[]<>\"-_.~"
)


def _host_desescapable(host: str) -> bool:
    """unescape(host, encodeHost) de net/url: False si Go da error.

    Un byte ASCII crudo debe ser de host (alfanumerico, sub-delims, `:[]<>"-_.~`); un %XX solo
    vale si decodifica un byte >= 0x80, salvo %25 (RFC 6874).
    """
    datos = host.encode("utf-8", "replace")
    i = 0
    while i < len(datos):
        c = datos[i]
        if c == 0x25:
            if (
                i + 2 >= len(datos)
                or datos[i + 1] not in _HEX
                or datos[i + 2] not in _HEX
            ):
                return False
            if int(datos[i + 1 : i + 3], 16) < 0x80 and datos[i : i + 3] != b"%25":
                return False
            i += 3
            continue
        if c < 0x80 and c not in _PERMITIDOS_EN_HOST:
            return False
        i += 1
    return True


def _host_de_uri_valido(host: str) -> bool:
    """parseHost de net/url (Go 1.26, el de los contratos del fleet) mas urlParse del validador.

    Un `[` solo vale en el indice 0 ("invalid IP-literal"), y lo de dentro debe ser una IPv6:
    parseHost exige netip.ParseAddr que no sea IPv4 y urlParse exige ademas net.ParseIP, que
    no admite zona (`%25eth0`). Fuera de corchetes, un `:` solo puede abrir el puerto.
    """
    i_corchete = host.rfind("[")
    if i_corchete > 0:
        return False
    if i_corchete == 0:
        cierre = host.rfind("]")
        if cierre < 0 or not _puerto_opcional(host[cierre + 1 :]):
            return False
        return _es_ipv6(host[1:cierre])
    nombre = host
    i = host.rfind(":")
    if i != -1:
        if not _puerto_opcional(host[i:]):
            return False
        nombre = host[:i]
    if ":" in nombre:
        return False
    return _host_desescapable(host)


def _es_uri(valor: object) -> bool:
    """isURI: url.Parse sin error Y URL absoluta (esquema obligatorio, host no).

    `mailto:a@b.c` y `urn:isbn:123` son validas (opacas); `http://` sin host tambien.
    """
    if not isinstance(valor, str):
        return True
    resto, _, fragmento = valor.partition("#")
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in resto):
        return False  # net/url mira los caracteres de control ANTES del fragmento
    if not _escapes_validos(fragmento):
        return False
    esquema = _ESQUEMA_DE_URI.match(resto)
    if esquema is None:
        return False
    resto = resto[esquema.end() :].partition("?")[0]
    if not resto.startswith("/"):
        return True  # URI opaca: Go no valida mas
    if resto.startswith("//"):
        resto = resto[2:]
        autoridad, barra, camino = resto.partition("/")
        camino = barra + camino
        usuario, arroba, host = autoridad.rpartition("@")
        if arroba and not (
            _INFO_DE_USUARIO.fullmatch(usuario) and _escapes_validos(usuario)
        ):
            return False
        if not _host_de_uri_valido(host):
            return False
        return _escapes_validos(camino)
    return _escapes_validos(resto)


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
