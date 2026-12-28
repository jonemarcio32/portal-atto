#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Empacota o código ORIGINAL do plugin (sem alterações) + o adaptador do portal em web/plugin_painel.zip,
que o Pyodide descompacta no navegador. Roda no deploy (GitHub Actions) e localmente."""
import os
import sys
import zipfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(RAIZ, "calculos", "painel_variabilidade")
ADAPTADOR = os.path.join(RAIZ, "web", "py", "adaptador_portal.py")
SAIDA = os.path.join(RAIZ, "web", "plugin_painel.zip")
RUSLE = os.path.join(RAIZ, "calculos", "rusle_conservacionista")
SAIDA_RUSLE = os.path.join(RAIZ, "web", "plugin_rusle.zip")
SHIM_OSGEO = os.path.join(RAIZ, "web", "py", "osgeo")
EXECUTOR_RUSLE = os.path.join(RAIZ, "web", "py", "rusle_web.py")
IGNORAR = ("tests", "__pycache__", "motor_zonas")  # o painel só precisa de core/ e ui/painel.html


def main(saida=SAIDA):
    if not os.path.exists(os.path.join(PLUGIN, "ui", "painel.html")):
        raise SystemExit("Falta calculos/painel_variabilidade/ui/painel.html (cópia do plugin).")
    n = 0
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for pasta, dirs, arqs in os.walk(PLUGIN):
            dirs[:] = [d for d in dirs if d not in IGNORAR]
            for a in arqs:
                if a.endswith((".pyc", ".md")):
                    continue
                cam = os.path.join(pasta, a)
                z.write(cam, os.path.relpath(cam, os.path.dirname(PLUGIN)))
                n += 1
        z.write(ADAPTADOR, "adaptador_portal.py")
    print("%s: %d arquivos, %.0f KB" % (saida, n + 1, os.path.getsize(saida) / 1024))


def main_rusle(saida=SAIDA_RUSLE):
    """Código ORIGINAL do RUSLE Conservacionista (processing/) + camada osgeo do navegador + executor."""
    n = 0
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for pasta, dirs, arqs in os.walk(os.path.join(RUSLE, "processing")):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for a in arqs:
                if a.endswith(".py") and a != "provider.py":  # o provider só serve ao QGIS
                    cam = os.path.join(pasta, a)
                    z.write(cam, os.path.relpath(cam, os.path.dirname(RUSLE)))
                    n += 1
        z.write(os.path.join(RUSLE, "__init__.py"), "rusle_conservacionista/__init__.py")
        for a in sorted(os.listdir(SHIM_OSGEO)):
            if a.endswith(".py"):
                z.write(os.path.join(SHIM_OSGEO, a), "osgeo/" + a)
                n += 1
        z.write(EXECUTOR_RUSLE, "rusle_web.py")
    print("%s: %d arquivos, %.0f KB" % (saida, n + 2, os.path.getsize(saida) / 1024))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "rusle":
        main_rusle(*sys.argv[2:3])
    else:
        main(*sys.argv[1:2])
        if len(sys.argv) < 2:
            main_rusle()
