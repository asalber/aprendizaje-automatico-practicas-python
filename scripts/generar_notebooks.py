#!/usr/bin/env python3
"""Genera un notebook de Jupyter para cada práctica del libro.

Cada notebook contiene los enunciados de los ejercicios y el código de las
soluciones, en el que se han eliminado las funciones e instrucciones más
relevantes para que las complete el alumno. Las líneas que se eliminan y las
instrucciones que se dan al alumno se definen en notebooks/huecos.yml.

Uso: python scripts/generar_notebooks.py [práctica.qmd ...]

Sin argumentos genera los notebooks de todas las prácticas que tengan huecos
definidos. Quarto lo ejecuta automáticamente antes de renderizar el libro
(opción pre-render de _quarto.yml).
"""

import ast
import json
import re
import sys
import textwrap
from pathlib import Path
from urllib.parse import quote

import yaml

RAIZ = Path(__file__).resolve().parent.parent
DIR_NOTEBOOKS = RAIZ / "notebooks"
URL_LIBRO = "https://aprendeconalf.es/aprendizaje-automatico-practicas-python/"
HUECO = "___"
MARCA = "# COMPLETAR:"
CONFIGURACION = "<configuración>"


# ---------------------------------------------------------------------------
# Utilidades de texto
# ---------------------------------------------------------------------------

def url_recurso(ruta):
    """URL publicada de un fichero del libro (datos, imágenes, capítulos)."""
    return URL_LIBRO + quote(ruta)


def quitar_notas_al_pie(texto):
    """Convierte las notas al pie en línea ^[...] en texto entre paréntesis."""
    salida, i = [], 0
    while True:
        j = texto.find("^[", i)
        if j < 0:
            salida.append(texto[i:])
            return "".join(salida)
        salida.append(texto[i:j])
        nivel, k = 0, j + 1
        while k < len(texto):
            if texto[k] == "[":
                nivel += 1
            elif texto[k] == "]":
                nivel -= 1
                if nivel == 0:
                    break
            k += 1
        salida.append(" (" + texto[j + 2:k] + ")")
        i = k + 1


def convertir_markdown(texto, referencias):
    """Adapta la sintaxis de Quarto al Markdown de Jupyter."""
    texto = quitar_notas_al_pie(texto)
    # Referencias cruzadas a ejercicios.
    texto = re.sub(r"@(exr-[\w-]+)",
                   lambda m: referencias.get(m.group(1), m.group(0)), texto)

    # Imágenes: URL publicada y sin atributos de tamaño.
    def imagen(m):
        alt, ruta = m.group(1), m.group(2)
        if not re.match(r"https?://", ruta):
            if not Path(ruta).suffix:
                ruta += ".svg"
            ruta = url_recurso(ruta)
        return f"![{alt}]({ruta})"
    texto = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)(\{[^}]*\})?", imagen, texto)

    # Enlaces a datos y a otros capítulos del libro.
    def enlace(m):
        ruta = m.group(2)
        if ruta.startswith("datos/"):
            ruta = url_recurso(ruta)
        elif ruta.endswith(".qmd"):
            ruta = url_recurso(ruta[:-4] + ".html")
        return f"[{m.group(1)}]({ruta})"
    texto = re.sub(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)", enlace, texto)

    # Spans con atributos: [texto]{.clase} -> texto
    texto = re.sub(r"\[([^\]]*)\]\{[^}]*\}", r"\1", texto)
    return texto


def adaptar_codigo(codigo):
    """Hace que el código funcione fuera del repositorio del libro."""
    # Los datos se leen de la web del libro.
    codigo = re.sub(r'(\.read_\w+\()"(datos/[^"]+)"',
                    lambda m: f'{m.group(1)}"{url_recurso(m.group(2))}"', codigo)
    # Los ficheros que se escriben se guardan en la carpeta del notebook.
    codigo = re.sub(r'(\.to_\w+\()"datos/(?:[^"]*/)?([^"/]+)"', r'\1"\2"', codigo)
    return codigo


# ---------------------------------------------------------------------------
# Huecos
# ---------------------------------------------------------------------------

def comentario(instrucciones, sangria):
    lineas = textwrap.wrap(instrucciones, width=max(40, 79 - len(sangria) - len(MARCA)))
    primera = f"{sangria}{MARCA} {lineas[0]}"
    resto = [f"{sangria}#   {l}" for l in lineas[1:]]
    return [primera] + resto


def hueco_por_defecto(linea):
    """Hueco para una línea, conservando la parte que no hay que completar.

    - Asignación: x = ___
    - Retorno: return ___
    - Condición: if ___:
    - Elemento de un diccionario: "clave": ___,
    - Argumento con nombre: nombre=___,
    """
    codigo = linea.split("  #")[0].rstrip()
    final = "," if codigo.endswith(",") else ""
    if codigo.startswith("return "):
        return f"return {HUECO}"
    m = re.match(r"^(if|elif|while)\s.*:$", codigo)
    if m:
        return f"{m.group(1)} {HUECO}:"
    m = re.match(r'^("[^"]*"|\'[^\']*\'):\s', codigo)
    if m:
        return f"{m.group(1)}: {HUECO}{final}"
    m = re.match(r"^(\w+)=(?!=)", codigo)
    if m:
        return f"{m.group(1)}={HUECO}{final}"
    m = re.match(r"^([\w\[\]\"'., ]+?)\s*(=|\+=|-=)\s*(?!=)", codigo)
    if m and len(m.group(0)) < len(codigo):
        return f"{m.group(1)} {m.group(2)} {HUECO}"
    return HUECO + final


def comprobar_huecos(codigo, practica):
    """Cada línea con un hueco debe ir precedida de un comentario con instrucciones,
    y el código debe seguir siendo Python sintácticamente válido."""
    lineas = codigo.split("\n")
    for i, linea in enumerate(lineas):
        if HUECO in linea and not linea.lstrip().startswith("#"):
            anterior = lineas[i - 1].lstrip() if i else ""
            if not anterior.startswith("#"):
                raise SystemExit(f"Hueco sin instrucciones en {practica}:\n{linea}")
    try:
        ast.parse(codigo)
    except SyntaxError as e:
        raise SystemExit(f"Código no válido en {practica} tras aplicar los huecos:\n{codigo}\n{e}")


class Huecos:
    """Aplica los huecos de una práctica a las celdas de código."""

    def __init__(self, especificacion, practica):
        self.practica = practica
        self.huecos = []
        for h in especificacion or []:
            codigo = [l.strip() for l in h["codigo"].strip("\n").split("\n")]
            self.huecos.append({
                "codigo": codigo,
                "hueco": h.get("hueco"),
                "instrucciones": h.get("instrucciones", "").strip(),
                "ocurrencia": h.get("ocurrencia", 1),
                "vistas": 0,
                "aplicado": False,
            })

    def aplicar(self, codigo):
        lineas = codigo.split("\n")
        for h in self.huecos:
            n = len(h["codigo"])
            i = 0
            while i + n <= len(lineas):
                if [l.strip() for l in lineas[i:i + n]] == h["codigo"]:
                    h["vistas"] += 1
                    if h["vistas"] == h["ocurrencia"]:
                        sangria = re.match(r"\s*", lineas[i]).group(0)
                        if h["hueco"] is not None:
                            nuevas = [sangria + l if l else l
                                      for l in h["hueco"].strip("\n").split("\n")]
                        elif n == 1:
                            nuevas = [sangria + hueco_por_defecto(lineas[i].strip())]
                        else:
                            nuevas = [sangria + HUECO]
                        reemplazo = nuevas
                        if h["instrucciones"]:
                            reemplazo = comentario(h["instrucciones"], sangria) + nuevas
                        lineas[i:i + n] = reemplazo
                        h["aplicado"] = True
                        i += len(reemplazo)
                        continue
                i += 1
        return "\n".join(lineas)

    def comprobar(self):
        errores = []
        for h in self.huecos:
            if not h["aplicado"]:
                errores.append(
                    f"  - {' / '.join(h['codigo'])} (encontrado {h['vistas']} veces, "
                    f"ocurrencia pedida {h['ocurrencia']})")
        if errores:
            raise SystemExit(f"Huecos no aplicados en {self.practica}:\n" + "\n".join(errores))


# ---------------------------------------------------------------------------
# Conversión de una práctica
# ---------------------------------------------------------------------------

RE_ABRE_DIV = re.compile(r"^(\s*):::+\s*\{(.*)\}\s*$")
RE_CIERRA_DIV = re.compile(r"^\s*:::+\s*$")
RE_ABRE_CODIGO = re.compile(r"^(\s*)(```+)\s*(\{?)([\w-]*)\}?\s*$")
RE_ITEM = re.compile(r"^([a-z])\.\s+(.*)$")


def numerar_ejercicios(lineas, capitulo):
    referencias, n = {}, 0
    for l in lineas:
        m = re.match(r"^\s*:::+\s*\{#(exr-[\w-]+)", l)
        if m:
            n += 1
            referencias[m.group(1)] = f"Ejercicio {capitulo}.{n}"
    return referencias


class Notebook:
    def __init__(self, referencias):
        self.celdas = []
        self.md = []
        self.referencias = referencias

    def texto(self, linea):
        self.md.append(linea)

    def cerrar_markdown(self):
        texto = "\n".join(self.md).strip("\n")
        texto = re.sub(r"\n{3,}", "\n\n", texto)
        if texto.strip():
            texto = convertir_markdown(texto, self.referencias)
            if self.celdas and self.celdas[-1]["cell_type"] == "markdown":
                self.celdas[-1]["source"] += "\n\n" + texto
            else:
                self.celdas.append({"cell_type": "markdown", "metadata": {}, "source": texto})
        self.md = []

    def codigo(self, codigo):
        self.cerrar_markdown()
        self.celdas.append({"cell_type": "code", "execution_count": None,
                            "metadata": {}, "outputs": [], "source": codigo.strip("\n")})

    def guardar(self, fichero):
        self.cerrar_markdown()
        for c in self.celdas:
            texto = c["source"]
            c["source"] = [l + "\n" for l in texto.split("\n")]
            c["source"][-1] = c["source"][-1].rstrip("\n")
        nb = {
            "cells": self.celdas,
            "metadata": {
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                "language_info": {"name": "python"},
            },
            "nbformat": 4,
            "nbformat_minor": 5,
        }
        for i, c in enumerate(nb["cells"]):
            c["id"] = f"celda-{i:03d}"
        fichero.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def configuracion(paquetes, oculta):
    """Une el bloque de paquetes con las opciones de la celda oculta de inicio."""
    codigo_paquetes = {l.split("#")[0].strip() for l in paquetes}
    extra = []
    saltar = False
    for l in oculta:
        if l.startswith("# Solo en PDF"):
            saltar = True
            continue
        if saltar:
            if l.startswith("pd.set_option(\"display.width\""):
                saltar = False
            continue
        if l.strip() and l.split("#")[0].strip() not in codigo_paquetes:
            extra.append(l)
    codigo = list(paquetes)
    if extra:
        codigo += ["", "# Opciones de visualización y de cálculo."] + extra
    return "\n".join(codigo)


def convertir(qmd, especificacion):
    texto = qmd.read_text(encoding="utf-8")
    cabecera = re.match(r"^---\n(.*?)\n---\n", texto, re.S)
    titulo = yaml.safe_load(cabecera.group(1))["title"]
    lineas = texto[cabecera.end():].split("\n")
    capitulo = int(qmd.name[:2])
    referencias = numerar_ejercicios(lineas, capitulo)
    huecos = Huecos(especificacion, qmd.name)
    nb = Notebook(referencias)

    url_practica = url_recurso(qmd.stem + ".html")
    nb.texto(f"# Práctica {capitulo}: {titulo}")
    nb.texto("")
    nb.texto(
        f"Este notebook contiene los ejercicios de la [práctica {capitulo}]({url_practica}) "
        f"del libro [Prácticas de Aprendizaje Automático con Python]({URL_LIBRO}) con el "
        "código de las soluciones incompleto. Cada hueco que debes rellenar está marcado "
        f"con `{HUECO}` y va precedido de un comentario `{MARCA}` con las instrucciones "
        "de lo que hay que hacer. Las soluciones completas están en la web del libro.")
    nb.texto("")
    nb.texto("Los ficheros de datos se leen directamente de la web del libro, por lo que "
             "es necesario tener conexión a internet.")
    nb.texto("")

    pila = []            # divs abiertos
    paquetes = None      # bloque con los paquetes necesarios
    oculta = []          # celdas ocultas de configuración
    en_ejercicios = False
    en_propuestos = False
    en_item = False
    n_items = 0
    i = 0
    while i < len(lineas):
        linea = lineas[i]

        # Bloques de código.
        m = RE_ABRE_CODIGO.match(linea)
        if m and (m.group(4) or m.group(3)):
            sangria, valla, ejecutable, lenguaje = m.groups()
            cuerpo = []
            i += 1
            while not re.match(rf"^\s*{valla}\s*$", lineas[i]):
                cuerpo.append(lineas[i][len(sangria):] if lineas[i].startswith(sangria) else lineas[i].lstrip())
                i += 1
            i += 1
            opciones = [l for l in cuerpo if l.startswith("#|")]
            cuerpo = [l for l in cuerpo if not l.startswith("#|")]
            if any(re.match(r"#\|\s*include:\s*false", o) for o in opciones):
                oculta += cuerpo
            elif lenguaje == "python" and not ejecutable and paquetes is None and en_ejercicios:
                paquetes = cuerpo
                nb.codigo(CONFIGURACION)   # se rellena al final
            elif lenguaje == "python" and ejecutable:
                codigo = huecos.aplicar(adaptar_codigo("\n".join(cuerpo)))
                comprobar_huecos(codigo, qmd.name)
                nb.codigo(codigo)
            else:
                nb.texto(f"```{lenguaje}")
                nb.texto(adaptar_codigo("\n".join(cuerpo)))
                nb.texto("```")
            continue

        # Apertura de divs.
        m = RE_ABRE_DIV.match(linea)
        if m:
            atributos = m.group(2)
            tipo = "otro"
            if "content-visible" in atributos or "content-hidden" in atributos:
                # Contenido específico de un formato (p. ej. el botón de descarga).
                nivel = 1
                i += 1
                while nivel:
                    if RE_ABRE_DIV.match(lineas[i]):
                        nivel += 1
                    elif RE_CIERRA_DIV.match(lineas[i]):
                        nivel -= 1
                    i += 1
                continue
            if atributos.strip().startswith("#exr-"):
                tipo = "ejercicio"
                nb.texto(f"### {referencias[atributos.strip()[1:].split()[0]]}")
                nb.texto("")
                en_item = False
                n_items = 0
            elif "callout" in atributos:
                tipo = "callout"
                j = i + 1
                titulo_callout = None
                if j < len(lineas) and re.match(r"^\s*##\s+", lineas[j]):
                    titulo_callout = re.sub(r"^\s*##\s+", "", lineas[j]).strip()
                    i = j
                if titulo_callout == "Solución":
                    tipo = "solucion"
                    nb.texto("")
                    nb.texto("**Solución**")
                    nb.texto("")
                elif 'collapse="true"' in atributos:
                    tipo = "desplegable"
                    nb.texto("")
                    nb.texto(f"<details><summary>{titulo_callout or 'Más información'}</summary>")
                    nb.texto("")
                elif titulo_callout:
                    nb.texto(f"**{titulo_callout}**")
                    nb.texto("")
            elif "panel-tabset" in atributos:
                tipo = "pestañas"
            pila.append(tipo)
            i += 1
            continue

        # Cierre de divs.
        if RE_CIERRA_DIV.match(linea) and pila:
            tipo = pila.pop()
            if tipo == "desplegable":
                nb.texto("")
                nb.texto("</details>")
                nb.texto("")
            elif tipo == "ejercicio":
                en_item = False
                if en_propuestos:
                    nb.codigo("")
            i += 1
            continue

        # Títulos de las pestañas.
        if pila and pila[-1] == "pestañas" and re.match(r"^\s*##\s+", linea):
            nb.texto("")
            nb.texto(f"**{linea.strip().lstrip('#').strip()}**")
            nb.texto("")
            i += 1
            continue

        # Secciones.
        if linea.startswith("## "):
            en_ejercicios = True
            en_propuestos = "Propuestos" in linea
            en_item = False
            nb.texto(linea)
            i += 1
            continue

        # Apartados de los ejercicios (a., b., ...).
        if "ejercicio" in pila:
            m = RE_ITEM.match(linea)
            if m:
                en_item = True
                nb.texto(f"**{chr(ord('a') + n_items)})** {m.group(2)}")
                n_items += 1
                i += 1
                continue
            if en_item and linea.startswith("    "):
                linea = linea[4:]

        nb.texto(linea)
        i += 1

    huecos.comprobar()

    # Celda de configuración en el lugar de la lista de paquetes.
    nb.cerrar_markdown()
    for c in nb.celdas:
        if c["source"] == CONFIGURACION:
            c["source"] = configuracion(paquetes, oculta)
    return nb


def main():
    especificaciones = yaml.safe_load((DIR_NOTEBOOKS / "huecos.yml").read_text(encoding="utf-8"))
    if len(sys.argv) > 1:
        ficheros = [RAIZ / Path(f).name for f in sys.argv[1:]]
    else:
        ficheros = [RAIZ / f"{p}.qmd" for p in especificaciones]
    for qmd in ficheros:
        nb = convertir(qmd, especificaciones.get(qmd.stem))
        destino = DIR_NOTEBOOKS / f"{qmd.stem}.ipynb"
        nb.guardar(destino)
        print(f"Generado {destino.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
