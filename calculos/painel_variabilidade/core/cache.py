# -*- coding: utf-8 -*-
"""Cache da coleta (0.21.0): o que foi baixado do Earth Engine para um talhão fica salvo na base e é reaproveitado
quando a consulta é a mesma (mesmo polígono, janela, data de corte e regras de coleta). Nada de cálculo é guardado
aqui: o número, o alerta e as zonas continuam sendo recalculados a cada análise, só a coleta é poupada."""
import datetime as dt
import hashlib
import json

VERSAO_COLETA = "2"          # subir quando mudar o que a coleta baixa ou como mede (invalida o cache antigo)
IDADE_SEGURA_DIAS = 10       # imagens dos últimos dias ainda podem chegar/mudar no Earth Engine
VALIDADE_RECENTE_H = 12      # coleta que alcança datas muito recentes só vale por algumas horas

# regras que só mexem no cálculo depois da coleta: mudar não exige baixar de novo
SO_CALCULO = {"tol_gd", "raio_passo", "raio_max", "min_vizinhos", "alvo_vizinhos", "fazendas", "dias_max_vizinho",
              "tbase", "tteto", "max_falhas_clima", "tau_zonas", "buscar_preliminar", "comparar_tau", "regra_zonas", "ignorar_cultivar"}


def chave(geojson, ponto, emerg, ate, corte, regras, normal_anos=None):
    base = {"v": VERSAO_COLETA, "geo": geojson, "ponto": [round(float(x), 6) for x in ponto],
            "emerg": str(emerg), "ate": str(ate), "corte": str(corte), "normal": normal_anos or 0,
            "regras": {k: v for k, v in sorted(regras.items()) if k not in SO_CALCULO}}
    return hashlib.sha256(json.dumps(base, sort_keys=True, default=str).encode()).hexdigest()


def vale(criado_iso, ate, agora=None):
    """Coleta que termina há mais de IDADE_SEGURA_DIAS dias vale sempre; as mais recentes valem por poucas horas."""
    agora = agora or dt.datetime.now()
    criado = dt.datetime.fromisoformat(criado_iso)
    ate = dt.date.fromisoformat(str(ate))
    if (criado.date() - ate).days >= IDADE_SEGURA_DIAS:
        return True
    return (agora - criado) <= dt.timedelta(hours=VALIDADE_RECENTE_H)


def _serie(s):
    return {d.isoformat(): list(v) for d, v in s.items()}


def _serie_volta(s):
    return {dt.date.fromisoformat(d): tuple(v) for d, v in s.items()}


def empacotar(medidas, clima, historico, pixels):
    return {"medidas": medidas, "clima": _serie(clima) if clima else None,
            "historico": _serie(historico) if historico else None, "pixels": pixels}


def desempacotar(d):
    return (d["medidas"], _serie_volta(d["clima"]) if d.get("clima") else None,
            _serie_volta(d["historico"]) if d.get("historico") else None, d.get("pixels"))
