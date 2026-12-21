# -*- coding: utf-8 -*-
"""Novo cálculo depois de o usuário mandar manter imagens no cálculo (botão "manter no cálculo").
Refaz a análise com as medidas já guardadas (sem Earth Engine) e grava uma execução nova. A anterior não muda."""
import datetime as dt

from . import analise
from . import calendario as cal_mod
from . import meteo as meteo_mod
from . import normal as normal_mod


def entradas_novas(cadastro, pontos):
    """O que a execução precisa guardar para poder ser refeita depois (a partir da 0.8.0)."""
    def reg(r):
        x = dict(r)
        for k in ("plantio", "emergencia_informada"):
            if isinstance(x.get(k), dt.date):
                x[k] = x[k].isoformat()
        return x
    return {"cadastro": {t: reg(r) for t, r in cadastro.items()},
            "pontos": {t: list(v) for t, v in pontos.items() if v}}


def _data(v):
    return dt.date.fromisoformat(v) if isinstance(v, str) and v else None


def _entradas_para_analise(ent):
    cadastro = {}
    for t, r in ent["cadastro"].items():
        x = dict(r)
        x["plantio"], x["emergencia_informada"] = _data(x.get("plantio")), _data(x.get("emergencia_informada"))
        cadastro[t] = x
    pontos = {t: tuple(v) for t, v in ent["pontos"].items()}
    clima = {t: {dt.date.fromisoformat(d): tuple(v) for d, v in s.items()} for t, s in ent["clima"].items()}
    return cadastro, pontos, clima


def _chuva_guardada(ent):
    """(chuva, irrigado, meteo, normal) guardados na execução, com as datas de volta ao formato de data."""
    ch = {t: {dt.date.fromisoformat(d): v for d, v in s.items()} for t, s in (ent.get("chuva") or {}).items()}
    return ch, list(ent.get("irrigado") or []), ent.get("meteo") or None, ent.get("normal") or None


def com_chuva(banco, eid, dados, versao):
    """Botão "Importar chuva": refaz a análise guardada com a chuva do CSV (core.chuva.ler_chuva_csv) e grava uma
    execução nova; a anterior não muda. Devolve o id da nova execução."""
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    if "cadastro" not in ent or "pontos" not in ent or "medidas" not in ent:
        raise ValueError("Este cálculo foi feito antes da versão 0.8.0 e não guardou o necessário para refazer. "
                         "Rode 'Nova análise'.")
    antigos = banco.resultados(eid)
    casam = [t for t in antigos if t in dados["chuva"]]
    if not casam:
        raise ValueError("Nenhum talhão do arquivo de chuva (%d estações) bate com os talhões desta análise."
                         % len(dados["chuva"]))
    cadastro, pontos, clima = _entradas_para_analise(ent)
    p = dict(ex["parametros"])
    corte = dt.date.fromisoformat(ex["data_corte"])
    chuva = {t: v for t, v in dados["chuva"].items() if t in cadastro}
    res = analise.analisar(cadastro, pontos, ent["medidas"], clima, corte, p, chuva, dados["irrigado"], ent.get("meteo"), ent.get("normal"), pixels=ent.get("pixels"), preliminares=ent.get("preliminares"))
    res = {t: r for t, r in res.items() if t in antigos}
    for t, erro in (ent.get("falhas") or {}).items():
        if t in res:
            res[t]["avisos"].append("Falha na coleta: %s" % str(erro)[:200])
    novas = dict(ent)
    novas["chuva"] = {t: {d.isoformat(): v for d, v in s.items()} for t, s in chuva.items()}
    novas["irrigado"] = [t for t in dados["irrigado"] if t in cadastro]
    novas["recalculo"] = {"de": eid, "chuva": len(casam)}
    return banco.salvar(res, corte, versao, "Chuva importada na execução %d (%d talhões)" % (eid, len(casam)), p, novas)


def com_meteo(banco, eid, base, versao):
    """Botão "Importar clima": base = core.meteo.ler_meteo (radiação, umidade e vento por talhão). Resolve o ET0 de cada
    talhão da análise (medido, interpolado ou estimado), refaz a análise guardada e grava uma execução nova. A chuva e
    a lista de irrigados já importadas continuam valendo."""
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    if "cadastro" not in ent or "pontos" not in ent or "medidas" not in ent:
        raise ValueError("Este cálculo foi feito antes da versão 0.8.0 e não guardou o necessário para refazer. "
                         "Rode 'Nova análise'.")
    antigos = banco.resultados(eid)
    casam = [t for t in antigos if t in base]
    if not casam:
        raise ValueError("Nenhum talhão da planilha de clima bate com os talhões desta análise.")
    cadastro, pontos, clima = _entradas_para_analise(ent)
    p = dict(analise.PADRAO)
    p.update(ex["parametros"])
    corte = dt.date.fromisoformat(ex["data_corte"])
    cals = [cal_mod.calendario(r, p["ciclo_desde"], p["dias_emerg"], p["antecedencia"], p["faixa"], p["previa"],
                               p["bloqueio"], p["idade_max"]) for r in cadastro.values()]
    ini = min(c["janela_ini"] for c in cals)
    fim = min(corte, max(c["limite_dados"] for c in cals))
    alvos = {t: pt for t, pt in pontos.items() if t in antigos}
    resolvido = meteo_mod.resolver(base, alvos, clima, ini, fim)
    chuva, irrigado, _m, nrm = _chuva_guardada(ent)
    res = analise.analisar(cadastro, pontos, ent["medidas"], clima, corte, ex["parametros"], chuva, irrigado, resolvido, nrm, pixels=ent.get("pixels"), preliminares=ent.get("preliminares"))
    res = {t: r for t, r in res.items() if t in antigos}
    for t, erro in (ent.get("falhas") or {}).items():
        if t in res:
            res[t]["avisos"].append("Falha na coleta: %s" % str(erro)[:200])
    novas = dict(ent)
    novas["meteo"] = resolvido
    novas["recalculo"] = {"de": eid, "meteo": len(casam)}
    return banco.salvar(res, corte, versao, "Clima importado na execução %d (%d talhões com dado)" % (eid, len(casam)),
                        ex["parametros"], novas)


def com_normal(banco, eid, hist, versao):
    """Calcula a normal climática dos graus-dia (core.normal) com o histórico de temperatura (talhão ou '*' ->
    {data: (tmin, tmax)}, 10 a 20 anos) e refaz a análise guardada com a data de alerta ajustada. Execução nova."""
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    if "cadastro" not in ent or "pontos" not in ent or "medidas" not in ent:
        raise ValueError("Este cálculo foi feito antes da versão 0.8.0 e não guardou o necessário para refazer. "
                         "Rode 'Nova análise'.")
    antigos = banco.resultados(eid)
    cadastro, pontos, clima = _entradas_para_analise(ent)
    p = dict(analise.PADRAO)
    p.update(ex["parametros"])
    nrm = normal_mod.resolver(hist, {t: r for t, r in cadastro.items() if t in antigos}, p)
    if not nrm:
        raise ValueError("Nenhum talhão tem %d anos de temperatura completos para a normal climática." % normal_mod.MIN_ANOS)
    corte = dt.date.fromisoformat(ex["data_corte"])
    chuva, irrigado, meteo, _n = _chuva_guardada(ent)
    res = analise.analisar(cadastro, pontos, ent["medidas"], clima, corte, ex["parametros"], chuva, irrigado, meteo, nrm, pixels=ent.get("pixels"), preliminares=ent.get("preliminares"))
    res = {t: r for t, r in res.items() if t in antigos}
    for t, erro in (ent.get("falhas") or {}).items():
        if t in res:
            res[t]["avisos"].append("Falha na coleta: %s" % str(erro)[:200])
    novas = dict(ent)
    novas["normal"] = nrm
    novas["recalculo"] = {"de": eid, "normal": len(nrm)}
    return banco.salvar(res, corte, versao, "Normal climática na execução %d (%d talhões)" % (eid, len(nrm)),
                        ex["parametros"], novas)


def faltam_safra_cultura(banco, eid):
    """Quantos talhões da execução guardada estão sem safra, sem cultura, ou com algum dos dois vazio."""
    cad = (banco.entradas(eid) or {}).get("cadastro") or {}
    vazio = lambda r, k: not str(r.get(k) or "").strip()
    return {"safra": sum(vazio(r, "safra") for r in cad.values()),
            "cultura": sum(vazio(r, "cultura") for r in cad.values()),
            "talhoes": sum(vazio(r, "safra") or vazio(r, "cultura") for r in cad.values())}


def com_cadastro(banco, eid, safra, cultura, versao):
    """Botão "Definir safra e cultura": completa só os campos VAZIOS do cadastro guardado (o que já veio preenchido não
    muda), refaz a análise com as medidas guardadas (sem Earth Engine) e grava uma execução nova. A chuva, o clima e a
    normal já importados continuam valendo."""
    safra, cultura = str(safra or "").strip(), str(cultura or "").strip()
    if not safra and not cultura:
        raise ValueError("Digite a safra, a cultura ou as duas.")
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    if "cadastro" not in ent or "pontos" not in ent or "medidas" not in ent:
        raise ValueError("Este cálculo foi feito antes da versão 0.8.0 e não guardou o necessário para refazer. "
                         "Rode 'Nova análise'.")
    falta = faltam_safra_cultura(banco, eid)
    if (not safra or not falta["safra"]) and (not cultura or not falta["cultura"]):
        raise ValueError("Nenhum talhão desta análise está com %s vazia: nada a completar."
                         % ("a safra" if safra and not cultura else "a cultura" if cultura and not safra else "safra ou cultura"))
    antigos = banco.resultados(eid)
    novas = dict(ent)
    novas["cadastro"] = {t: dict(r) for t, r in ent["cadastro"].items()}
    for r in novas["cadastro"].values():
        if safra and not str(r.get("safra") or "").strip():
            r["safra"] = safra
        if cultura and not str(r.get("cultura") or "").strip():
            r["cultura"] = cultura
    cadastro, pontos, clima = _entradas_para_analise(novas)
    corte = dt.date.fromisoformat(ex["data_corte"])
    chuva, irrigado, meteo, nrm = _chuva_guardada(ent)
    res = analise.analisar(cadastro, pontos, ent["medidas"], clima, corte, ex["parametros"], chuva, irrigado, meteo, nrm, pixels=ent.get("pixels"), preliminares=ent.get("preliminares"))
    res = {t: r for t, r in res.items() if t in antigos}
    for t, erro in (ent.get("falhas") or {}).items():
        if t in res:
            res[t]["avisos"].append("Falha na coleta: %s" % str(erro)[:200])
    novas["recalculo"] = {"de": eid, "cadastro": falta["talhoes"]}
    quais = " e ".join(x for x in (("safra " + safra) if safra else "", ("cultura " + cultura) if cultura else "") if x)
    return banco.salvar(res, corte, versao, "Cadastro completado na execução %d (%s)" % (eid, quais),
                        ex["parametros"], novas)


def refazer(banco, eid, manter, versao, observacao=""):
    """manter: {talhao: [datas ISO]}. Devolve o id da nova execução."""
    manter = {t: sorted(set(d)) for t, d in (manter or {}).items() if d}
    if not manter:
        raise ValueError("Marque pelo menos uma imagem para manter no cálculo.")
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    if "cadastro" not in ent or "pontos" not in ent:
        raise ValueError("Este cálculo foi feito antes da versão 0.8.0 e não guardou o necessário para refazer. "
                         "Rode 'Nova análise'.")
    antigos = banco.resultados(eid)
    ja = ex["parametros"].get("liberadas") or {}
    for t, datas in manter.items():
        for d in datas:
            if d in (ja.get(t) or []):
                raise ValueError("A imagem de %s do talhão %s já foi mantida no cálculo." % (
                    dt.date.fromisoformat(d).strftime("%d/%m/%Y"), t))
            c = [m for m in (antigos.get(t) or {}).get("cenas", []) if m["data"] == d]
            if not c or not c[0].get("suspeita"):
                raise ValueError("A imagem de %s do talhão %s não está retirada por regra de queda de NDVI; "
                                 "o botão não libera imagens pouco observadas nem pixels com nuvem."
                                 % (dt.date.fromisoformat(d).strftime("%d/%m/%Y"), t))
    cadastro, pontos, clima = _entradas_para_analise(ent)
    p = dict(ex["parametros"])
    lib = {t: list(v) for t, v in (p.get("liberadas") or {}).items()}
    for t, datas in manter.items():
        lib[t] = sorted(set(lib.get(t, [])) | set(datas))
    p["liberadas"] = lib
    corte = dt.date.fromisoformat(ex["data_corte"])
    res = analise.analisar(cadastro, pontos, ent["medidas"], clima, corte, p, *_chuva_guardada(ent), pixels=ent.get("pixels"), preliminares=ent.get("preliminares"))
    res = {t: r for t, r in res.items() if t in antigos}
    for t, erro in (ent.get("falhas") or {}).items():
        if t in res:
            res[t]["avisos"].append("Falha na coleta: %s" % str(erro)[:200])
    novas = dict(ent)
    novas["recalculo"] = {"de": eid, "mantidas": manter}
    novo = banco.salvar(res, corte, versao, "Recalculado da execução %d com imagens mantidas" % eid, p, novas)
    banco.salvar_validacoes(novo, [(t, d) for t, ds in manter.items() for d in ds], observacao)
    return novo


def com_clima_ext(banco, eid, serie, resumo, versao):
    """Botão "Buscar chuva e radiação": guarda na execução nova a chuva e a radiação do ciclo inteiro de cada talhão
    (serie: talhão -> {iso: [mm, MJ/m², 'real'|'previsao']}; resumo: talhão -> contagem). Os resultados não mudam: é
    material para o estudo clima × colheita (não altera datas nem alertas). A anterior continua guardada."""
    ex = {x["id"]: x for x in banco.execucoes()}[eid]
    ent = banco.entradas(eid)
    antigos = banco.resultados(eid)
    casam = [t for t in antigos if serie.get(t)]
    if not casam:
        raise ValueError("O Earth Engine não devolveu chuva nem radiação para nenhum talhão desta análise.")
    novas = dict(ent)
    novas["clima_ext"] = {t: serie[t] for t in casam}
    novas["clima_ext_resumo"] = {t: resumo.get(t) for t in casam}
    novas["recalculo"] = {"de": eid, "clima_ext": len(casam)}
    corte = dt.date.fromisoformat(ex["data_corte"])
    return banco.salvar(antigos, corte, versao, "Chuva e radiação do ciclo na execução %d (%d talhões)" % (eid, len(casam)),
                        ex["parametros"], novas)
