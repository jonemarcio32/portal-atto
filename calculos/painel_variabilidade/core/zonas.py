# -*- coding: utf-8 -*-
"""Datas e parâmetros entregues ao motor de zonas do painel (cópia do Zonas de Colheita 1.3.6).

As zonas podem usar uma composição de várias imagens; a conferência usa uma imagem só.
As duas respeitam o mesmo limite: nada depois de fim do ciclo − bloqueio, nem depois de "dados até"."""
import datetime as dt

ALGORITMO = "painelzonas:zonas_maturacao"
PRIMEIRO_EMBEDDING = 2017  # início da coleção anual no Earth Engine


def _br(d):
    return d.strftime("%d/%m/%Y")


def datas_retiradas(cenas, inicio, fim):
    """Datas (ISO, ordenadas) de imagens retiradas do cálculo por regra de queda de NDVI, dentro da janela.
    Quem foi mantido no cálculo pelo usuário já vem sem 'suspeita'."""
    return sorted({m["data"] for m in cenas or [] if m.get("suspeita") and inicio <= m["data"] <= fim})


def janela(reg, cal, corte, p, fora=()):
    """Janela = alerta ± faixa, do calendário. Levanta ValueError se ainda não dá para gerar.
    fora: datas de imagens retiradas pela queda de NDVI (só na regra nova das zonas)."""
    if p.get("regra_zonas", 1) >= 2:
        j = _janela_nova(reg, cal, corte, p)
        if fora:
            j["DATAS_FORA"] = sorted(set(fora))
        return j
    plantio = reg.get("plantio")
    if plantio is None:
        raise ValueError("Sem data de plantio: não há como definir a janela das zonas.")
    ultima = min(corte, cal["limite_dados"])
    inicio = cal["faixa_ini"]
    fim = min(cal["faixa_fim"], ultima)
    if fim < inicio:
        raise ValueError("Zonas não geradas: a janela começa em %s e os dados vão só até %s."
                         % (_br(inicio), _br(ultima)))
    if inicio < plantio:
        raise ValueError("Zonas não geradas: a janela começaria antes do plantio. Confira o ciclo.")
    depois = max(0, min(int(p["margem_depois"]), (ultima - fim).days))
    j = {"SEASON": plantio.isoformat(), "START": inicio.isoformat(), "END": fim.isoformat(),
         "BUFB": int(p["margem_antes"]), "BUFA": depois, "ultima_data": ultima.isoformat()}
    return _com_nuvem(j, p)


def data_plantio_zonas(r, janela):
    """Data usada para escolher o ano do embedding das zonas. Sem janela: None. Sem plantio no cadastro (só a
    emergência informada), vale o início da safra da própria janela (SEASON), que já é a emergência nesse caso."""
    if not janela:
        return None
    return dt.date.fromisoformat(r.get("plantio") or janela["SEASON"])


def _com_nuvem(j, p):
    if "cs_min" in p:  # mesmo limite de nuvem do número; cálculos antigos ficam no padrão das zonas
        j["CSPLUS"] = float(p["cs_min"])
    if p.get("regra_nuvem", 1) >= 2:  # regra única: todos os ajustes de nuvem valem também para as zonas
        j.update(CLOUDP=int(p["cloud_prob"]), NUVEMFIS=p["nuvem_ndvi"] > 0,
                 NUVNDVI=float(p["nuvem_ndvi"]), NUVNDMI=float(p["nuvem_ndmi"]))
    return j


def _janela_nova(reg, cal, corte, p):
    """Regra da parte 3B-1: imagens dos 35 dias até o limite normal (ciclo − 15); a reserva vai até o limite final
    (ciclo − 7) e só completa pixels que faltam. Sem margens. Só com a data de emergência informada."""
    if cal.get("emergencia_origem") != "informada":
        raise ValueError("Zonas só são geradas com a data de emergência informada. Informe a emergência no cadastro do talhão e faça uma Nova análise.")
    ultima = min(corte, cal["limite_dados"])
    inicio = max(cal["janela_ini"], cal["emergencia"])
    fim = min(cal["referencia"], ultima)
    if fim < inicio:
        raise ValueError("Zonas não geradas: a janela começa em %s e os dados vão só até %s." % (_br(inicio), _br(ultima)))
    plantio = reg.get("plantio")
    safra = plantio if plantio is not None and plantio <= inicio else cal["emergencia"]
    j = {"SEASON": safra.isoformat(), "START": inicio.isoformat(), "END": fim.isoformat(), "BUFB": 0,
         "BUFA": max(0, (ultima - fim).days), "ultima_data": ultima.isoformat(),
         "REFDIA": cal["referencia"].isoformat(), "TAU": float(p["tau_zonas"]),
         "MINANCORA": float(p.get("min_numero", 90.0))}
    j["COMPARAR_TAU"] = [t for t in (7.0, 14.0, 21.0) if t != j["TAU"]] if p.get("comparar_tau") else []
    return _com_nuvem(j, p)


LIMITE_FORA_OPTICO = 30.0   # % da área; acima disso a confiança das zonas é baixa


LIMITE_ESTABILIDADE = 0.30  # rho abaixo disso: a zona muda muito se esconder a imagem âncora


def confianca_zonas(st):
    """Baixa: radar + embedding + área sem classe passam de 30% do talhão (o óptico de outra data não conta como
    'fora do óptico'), ou a estabilidade temporal (serie_val_rho, teste de esconder a âncora) fica abaixo de 0,30.
    Média: nenhuma imagem chegou ao mínimo de cobertura e a âncora é a mais limpa que havia, ou a série usada tem
    só 1 imagem. Alta: os demais casos. 'motivos' diz por que não é alta."""
    if not any(k in st for k in ("pct_radar_cal", "pct_radar_puro", "pct_embedding", "pct_sem_classe")):
        return {"nivel": "indeterminada", "pct_fora_optico": None, "limite": LIMITE_FORA_OPTICO}
    fora = round(sum(float(st.get(k) or 0) for k in ("pct_radar_cal", "pct_radar_puro", "pct_embedding",
                                                    "pct_sem_classe", "pct_rgb_prelim")), 1)
    if st.get("prelim_forcada"):   # com a preliminar marcada, o RGB não é "falta de óptico": havia imagem tratada
        fora = round(sum(float(st.get(k) or 0) for k in ("pct_radar_cal", "pct_radar_puro", "pct_embedding",
                                                        "pct_sem_classe")), 1)
    rho = st.get("serie_val_rho")
    uma = len(st.get("imagens_usadas") or []) == 1
    motivos, nivel = [], "alta"
    if st.get("ancora_sem_minimo"):
        nivel = "media"
        motivos.append("nenhuma imagem chegou ao mínimo de cobertura")
    if uma:
        nivel = "media"
        motivos.append("série de 1 imagem só")
    if rho is not None and float(rho) < LIMITE_ESTABILIDADE:
        nivel = "baixa"
        motivos.append("baixa estabilidade temporal (rho %.2f, mínimo %.2f)" % (float(rho), LIMITE_ESTABILIDADE))
    forcada = bool(st.get("prelim_forcada"))
    if forcada:   # 0.29.0: o usuário marcou a imagem preliminar; havia referência tratada
        from ..motor_zonas import rgb_prelim as _rp
        nivel = "baixa"
        c = st.get("rgb_prelim_concord")
        motivos.append("! imagem preliminar usada por marcação no painel (NGRDI relativo, sem correção atmosférica); "
                       "concordância com o mapa tratado: %s (%s)" % (
                           "sem medida" if c is None else "rho %.2f" % float(c),
                           _rp.classe_concordancia(None if c is None else float(c))))
    elif float(st.get("pct_rgb_prelim") or 0) > 0:
        nivel = "baixa"
        motivos.append("PRELIMINAR: %.1f%% das zonas simuladas pelo índice de área foliar RGB (sem referência tratada)"
                       % float(st["pct_rgb_prelim"]))
    if fora > LIMITE_FORA_OPTICO and not forcada:
        nivel = "baixa"
        motivos.append("%.1f%% da área sem imagem óptica (limite %d%%)" % (fora, LIMITE_FORA_OPTICO))
    return {"nivel": nivel, "pct_fora_optico": fora, "limite": LIMITE_FORA_OPTICO,
            "ancora_sem_minimo": bool(st.get("ancora_sem_minimo")), "motivos": motivos,
            "rho_estabilidade": None if rho is None else round(float(rho), 3)}


def resumo_zonas(st):
    """O que o painel mostra de cada talhão: origem dos pixels (%), confiança e imagens usadas ou de fora."""
    if not st.get("ordem_fontes"):   # só a regra nova mede a origem e a confiança das zonas
        return None
    g = lambda k: float(st.get(k) or 0)
    out = {"origem": {"optico": g("pct_optico"), "optico_outra_data": g("pct_optico_preench"),
                      "radar": round(g("pct_radar_cal") + g("pct_radar_puro"), 1),
                      "embedding": g("pct_embedding"), "rgb_preliminar": g("pct_rgb_prelim"), "sem_classe": g("pct_sem_classe")},
           "confianca": confianca_zonas(st), "imagens_usadas": list(st.get("imagens_usadas") or []),
           "imagens_fora": list(st.get("imagens_fora") or [])}
    if st.get("prelim_forcada"):   # 0.29.0: imagem preliminar marcada pelo usuário
        from ..motor_zonas import rgb_prelim as _rp
        c = st.get("rgb_prelim_concord")
        out["prelim_forcada"] = {"datas": list(st.get("prelim_datas") or []), "concordancia": c,
                                 "n": int(st.get("rgb_prelim_concord_n") or 0),
                                 "classe": _rp.classe_concordancia(None if c is None else float(c))}
    for k in ("ancora_escolhida", "ancora_escolhida_ausente"):   # só quando o usuário escolheu a âncora (0.19.1)
        if st.get(k):
            out[k] = st[k]
    return out


def ano_embedding(plantio, disponivel):
    """Ano anterior ao do plantio, ou o disponível antes dele. Nunca o ano da safra."""
    for ano in range(plantio.year - 1, PRIMEIRO_EMBEDDING - 1, -1):
        if disponivel(ano):
            return ano
    return None


def parametros_plugin(j, ano_emb, entrada, pasta, projeto, ncls=None):
    """Só o que as regras mandam; o resto fica no padrão do próprio cálculo das zonas."""
    q = {"INPUT": entrada, "FIELD_ID": "TALHAO", "SEASON": j["SEASON"], "START": j["START"], "END": j["END"],
         "BUFB": j["BUFB"], "BUFA": j["BUFA"], "PROJECT": projeto or "", "OUTDIR": pasta,
         "USEEMB": ano_emb is not None}
    if ano_emb is not None:
        q["EMBYEAR"] = ano_emb
    if ncls:  # número de regiões conforme a área do talhão (core/regioes.py)
        q["NCLS"] = int(ncls)
    if "REFDIA" in j:  # regra nova: o peso conta a distância ao limite normal; a janela já traz os 35 dias
        q.update(REFDIA=j["REFDIA"], SERTAU=j["TAU"], LOOKBACK=5, MINANCORA=j.get("MINANCORA", 90.0))
        if j.get("ANCORA"):  # imagem âncora escolhida pelo usuário (0.19.1); sem ela, a regra de sempre
            q["ANCORA"] = j["ANCORA"]
    if j.get("PRELIMUSAR"):  # 0.29.0: imagem preliminar marcada no painel (só as datas marcadas)
        q["PRELIMUSAR"] = True
        q["RGBPRELIM"] = True
        q["PRELIMDATAS"] = ",".join(sorted(set(j.get("PRELIMDATAS") or [])))
    if j.get("DATAS_FORA"):  # imagens retiradas pela queda de NDVI também ficam fora das zonas
        q["DATAS_FORA"] = ",".join(j["DATAS_FORA"])
    for chave in ("CLOUDP", "CSPLUS", "NUVEMFIS", "NUVNDVI", "NUVNDMI"):
        if chave in j:
            q[chave] = j[chave]
    return q
