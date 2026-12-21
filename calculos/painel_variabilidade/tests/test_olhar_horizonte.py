# -*- coding: utf-8 -*-
"""0.28.5: 'para olhar hoje' só para talhão com colheita (entrada prevista) próxima."""
from painel_variabilidade.core import resumo

ORD = {"verificar": True, "diverge": None}


def _r(entrada, ate="2026-12-20", estresse=None, alerta=None):
    r = {"dados_ate": ate, "calendario": {"referencia": alerta or entrada or "2027-03-01"}}
    if entrada:
        r["entrada"] = {"data": entrada}
    if estresse:
        r["estresse"] = {"nivel": estresse}
    return r


def test_so_entra_quem_tem_entrada_dentro_do_horizonte():
    res = {"perto": _r("2027-01-05"), "limite": _r("2027-01-10"), "jan": _r("2027-01-20"), "fev": _r("2027-02-10")}
    ordem = {t: dict(ORD) for t in res}
    out = resumo.para_olhar(res, ordem=ordem, horizonte=21)
    assert sorted(out) == ["limite", "perto"]


def test_atrasado_continua_entrando():
    res = {"vencido": _r("2026-12-10")}
    assert list(resumo.para_olhar(res, ordem={"vencido": dict(ORD)}, horizonte=21)) == ["vencido"]


def test_estresse_tambem_respeita_o_horizonte():
    res = {"longe": _r("2027-02-10", estresse="provavel"), "perto": _r("2026-12-30", estresse="provavel")}
    ordem = {t: {"verificar": False, "diverge": None} for t in res}
    assert list(resumo.para_olhar(res, ordem=ordem, horizonte=21)) == ["perto"]


def test_sem_entrada_usa_o_alerta_e_horizonte_none_nao_filtra():
    res = {"a": _r(None, alerta="2027-03-01")}
    o = {"a": {"verificar": True, "diverge": None, "alerta": "2027-03-01"}}
    assert resumo.para_olhar(res, ordem=o, horizonte=21) == {}
    assert list(resumo.para_olhar(res, ordem=o, horizonte=None)) == ["a"]


def test_sem_imagem_recente_tambem_respeita_o_horizonte():
    res = {"perto": _r("2027-01-05"), "longe": _r("2027-02-20")}
    for r in res.values():
        r["cenas"] = []
    out = resumo.resumo_do_dia(res, horizonte=21)
    assert out["sem_imagem_recente"] == ["perto"]
