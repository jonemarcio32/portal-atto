#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Coleta opcional de cenas Sentinel-2 via Google Earth Engine (conta do responsável / Márcio).

NUNCA coloque chaves, senhas ou tokens no repositório.
Use variáveis de ambiente / GitHub Secrets:
- GEE_PROJECT
- GEE_SERVICE_ACCOUNT_JSON  (opcional, recomendado para GitHub Actions)
- GEE_REFRESH_TOKEN         (opcional, conta pessoal OAuth)
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "calculos"))


def iniciar_ee():
    try:
        import ee
    except ImportError:
        raise RuntimeError("Biblioteca 'earthengine-api' não instalada.")

    project = (os.environ.get("GEE_PROJECT") or "").strip()
    sa_json = (os.environ.get("GEE_SERVICE_ACCOUNT_JSON") or "").strip()
    refresh_token = (os.environ.get("GEE_REFRESH_TOKEN") or "").strip()

    if not project:
        raise RuntimeError("Variável/Secret GEE_PROJECT não configurada.")

    if sa_json:
        sa = json.loads(sa_json)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(sa, tf)
            tmp_path = tf.name
        try:
            creds = ee.ServiceAccountCredentials(sa["client_email"], tmp_path)
            ee.Initialize(credentials=creds, project=project)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        return ee

    if refresh_token:
        from google.oauth2.credentials import Credentials
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
        )
        ee.Initialize(credentials=creds, project=project)
        return ee

    # Fallback: autenticação local já existente na máquina do responsável
    ee.Initialize(project=project)
    return ee


def main():
    p = argparse.ArgumentParser(description="Coleta cenas Sentinel-2 no GEE (conta do Márcio).")
    p.add_argument("--corte", default="")
    p.add_argument("--dias", type=int, default=60)
    args = p.parse_args()

    corte = dt.date.fromisoformat(args.corte) if args.corte else dt.date.today()
    inicio = corte - dt.timedelta(days=args.dias)

    try:
        ee = iniciar_ee()
        print(f"GEE inicializado com sucesso. Janela: {inicio.isoformat()} até {corte.isoformat()}.")
        # A lógica completa de máscara e pixels está preservada em:
        # calculos/painel_variabilidade/gee.py e motor_zonas/mascara.py
        # Este ponto integra com os polígonos locais quando fornecidos fora do repositório.
    except Exception as exc:
        print(f"Aviso: coleta GEE não executada ({exc}).")
        print("Configure os GitHub Secrets (GEE_PROJECT e credencial) ou rode localmente na conta do responsável.")
        sys.exit(0)


if __name__ == "__main__":
    main()
