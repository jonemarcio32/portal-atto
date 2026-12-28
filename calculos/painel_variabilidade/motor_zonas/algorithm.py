# -*- coding: utf-8 -*-
"""Algoritmo do Processing: Zonas de maturação (óptico + radar)."""
import json
import os

import numpy as np

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsField, QgsFields, QgsFillSymbol, QgsGeometry,
                       QgsCategorizedSymbolRenderer, QgsRendererCategory,
                       QgsProcessing, QgsProcessingAlgorithm,
                       QgsProcessingException, QgsProcessingLayerPostProcessorInterface,
                       QgsProcessingParameterBoolean,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField, QgsProcessingParameterFile,
                       QgsProcessingParameterFolderDestination,
                       QgsProcessingParameterNumber, QgsProcessingParameterString,
                       QgsWkbTypes)

from . import audit, cbers, engine, forest, gee_source, radar_features, raster_io, regra_zonas, rgb_prelim
from ..core import regioes
from .rotulos import origem_numero
from . import medias_resumo
from . import selection as sel

_POSTPROCESSORS = []     # mantém referências vivas (exigência do Processing)

# ---- compatibilidade QGIS 3.x / 4.x ---------------------------------------
try:
    _NUM_INT = Qgis.ProcessingNumberParameterType.Integer
    _NUM_DBL = Qgis.ProcessingNumberParameterType.Double
except Exception:  # noqa: BLE001
    _NUM_INT = QgsProcessingParameterNumber.Integer
    _NUM_DBL = QgsProcessingParameterNumber.Double

try:
    _FIELD_ANY = Qgis.ProcessingFieldParameterDataType.Any
except Exception:  # noqa: BLE001
    _FIELD_ANY = QgsProcessingParameterField.Any

try:
    _POLY_SRC = Qgis.ProcessingSourceType.VectorPolygon
except Exception:  # noqa: BLE001
    _POLY_SRC = QgsProcessing.TypeVectorPolygon

try:
    _ANY_TABLE = Qgis.ProcessingSourceType.Vector
except Exception:  # noqa: BLE001
    _ANY_TABLE = QgsProcessing.TypeVector

_S1_MAX_DT = 12      # dias máx. entre a última passagem Sentinel-1 e a janela para o radar entrar

try:
    _FLAG_ADV = Qgis.ProcessingParameterFlag.Advanced
except Exception:  # noqa: BLE001
    from qgis.core import QgsProcessingParameterDefinition as _PD
    _FLAG_ADV = _PD.FlagAdvanced

try:
    _WKB_MULTIPOLY = Qgis.WkbType.MultiPolygon
except Exception:  # noqa: BLE001
    _WKB_MULTIPOLY = QgsWkbTypes.MultiPolygon


def _make_field(name, kind):
    """QgsField compatível com Qt5 (QVariant) e Qt6 (QMetaType)."""
    try:
        from qgis.PyQt.QtCore import QMetaType
        t = {"s": QMetaType.Type.QString, "i": QMetaType.Type.Int,
             "d": QMetaType.Type.Double}[kind]
        return QgsField(name, t)
    except Exception:  # noqa: BLE001
        from qgis.PyQt.QtCore import QVariant
        t = {"s": QVariant.String, "i": QVariant.Int, "d": QVariant.Double}[kind]
        return QgsField(name, t)


_ST_KEYS = ("modo", "medias_origem", "n_pixels", "ndmi_med_talhao", "ndre_med_talhao", "spread_ndmi", "spread_ndre", "ndvi_med_talhao", "spread_ndvi", "opt_frac", "opt_frac_principal", "rad_frac", "rho",
            "radar_origem", "radar_modelo_rho", "radar_modelo_blocos", "radar_r2_cv",
            "radar_rho_cv", "cenas_preenchimento", "serie_cenas", "serie_idade_med_dias",
            "serie_idade_p90_dias", "serie_pct_fraca", "serie_ref_x_outras_ndmi", "serie_ref_x_outras_ndre", "serie_ref_usada", "serie_rho_pares", "serie_rho_pares_med", "serie_val_rho", "serie_val_rho_cena_unica", "serie_val_cenas",
            "emb_r2_cv", "emb_rho_cv", "emb_blocos", "emb_var_expl", "pct_embedding")
_ST_KEYS_NOVA = ("pct_rgb_prelim", "rgb_prelim_rho", "prelim_forcada", "prelim_datas", "rgb_prelim_concord",
                 "rgb_prelim_concord_n", "pct_optico", "pct_optico_preench", "pct_radar_cal", "pct_radar_puro", "pct_sem_classe",
                 "imagens_usadas", "imagens_fora", "ordem_fontes", "ancora_sem_minimo", "ancora_escolhida", "ancora_escolhida_ausente")   # só na regra nova das zonas (parte 3B-1)
_META_KEYS = ("janela", "janela_busca", "inicio_safra", "data_optico", "sensor_optico", "frac_limpa_ref",
              "offset_dias_optico", "datas_preenchimento", "s1_orbita", "s1_sentido",
              "s1_datas_recentes", "s1_n_serie", "s1_total_imagens", "serie_datas", "serie_ref",
              "embedding_ano")


def _slim(st, meta):
    """Resumo enxuto por talhão: só o que serve para interpretar o resultado."""
    d = {k: st[k] for k in _ST_KEYS if st.get(k) is not None}
    if st.get("ordem_fontes"):
        d.update({k: st[k] for k in _ST_KEYS_NOVA if st.get(k) is not None})
    d.update({k: meta[k] for k in _META_KEYS if meta.get(k) is not None})
    o = origem_numero(st, meta)
    if o:
        d["origem_medias_talhao"] = o   # só rótulo: de qual imagem vêm as medianas acima (não muda número)
    d["avisos"] = list(meta.get("avisos", [])) + list(st.get("avisos", []))
    return d


def _cleanup(fetched, outdir, tid):
    """Apaga os insumos brutos do talhão (o que importa já está no resumo e nos mapas)."""
    paths = []
    specs = [fetched.get(k) for k in ("optico", "ndvi", "radar", "rgb", "radfeat", "serie", "emb")]
    specs += list(fetched.get("optico_fill") or [])
    for sp in specs:
        if not sp:
            continue
        if "single" in sp:
            paths.append(sp["single"])
        else:
            paths += list(sp.get("multi", {}).values())
    paths.append(os.path.join(outdir, "%s_meta.json" % tid))
    for pth in paths:
        try:
            os.remove(pth)
        except OSError:
            pass


def _zip_envio(outdir):
    """Um único .zip pequeno para enviar: resumo + painéis de auditoria."""
    import zipfile
    zp = os.path.join(outdir, "resultado_para_envio.zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in sorted(os.listdir(outdir)):
            if fn == "resumo_talhoes.json" or fn.endswith("_auditoria.png"):
                z.write(os.path.join(outdir, fn), fn)
    return zp


COLORS = ["#d73027", "#fc8d59", "#fee08b", "#91cf60", "#1a9850"]   # 1 = mais adiantada


def class_label(c, n):
    return regioes.rotulo(c, n)   # R1 = mais adiantada


class _Styler(QgsProcessingLayerPostProcessorInterface):
    def __init__(self, ncls):
        super().__init__()
        self.ncls = ncls

    def postProcessLayer(self, layer, context, feedback):
        try:
            cats = []
            for c in range(1, self.ncls + 1):
                col = COLORS[int(round((c - 1) * (len(COLORS) - 1) / max(self.ncls - 1, 1)))]
                sym = QgsFillSymbol.createSimple({"color": col, "outline_color": "#232323",
                                                  "outline_width": "0.1"})
                cats.append(QgsRendererCategory(c, sym, class_label(c, self.ncls)))
            layer.setRenderer(QgsCategorizedSymbolRenderer("CLASSE", cats))
            layer.triggerRepaint()
        except Exception as e:  # noqa: BLE001
            feedback.pushWarning("não foi possível aplicar o estilo: %s" % e)


class ZonasMaturacaoAlgorithm(QgsProcessingAlgorithm):
    INPUT = "INPUT"
    FIELD_ID = "FIELD_ID"
    START = "START"
    END = "END"
    BUFB = "BUFB"
    BUFA = "BUFA"
    SEASON = "SEASON"
    PROJECT = "PROJECT"
    CLOUDP = "CLOUDP"
    CSPLUS = "CSPLUS"
    NUVEMFIS = "NUVEMFIS"
    NUVNDVI = "NUVNDVI"
    NUVNDMI = "NUVNDMI"
    MINFRAC = "MINFRAC"
    NCLS = "NCLS"
    WNDMI = "WNDMI"
    WLOSS = "WLOSS"
    USELS = "USELS"
    MAXFILL = "MAXFILL"
    USERADAR = "USERADAR"
    KEEPRAW = "KEEPRAW"
    EDGE = "EDGE"
    TABLE = "TABLE"
    T_ID = "T_ID"
    T_PLANT = "T_PLANT"
    T_INI = "T_INI"
    T_FIM = "T_FIM"
    INCL_OUT = "INCL_OUT"
    R2MIN = "R2MIN"
    USESERIE = "USESERIE"
    LOOKBACK = "LOOKBACK"
    MAXSER = "MAXSER"
    FEATHER = "FEATHER"
    SERTAU = "SERTAU"
    REFDIA = "REFDIA"
    DATAS_FORA = "DATAS_FORA"
    MINANCORA = "MINANCORA"
    ANCORA = "ANCORA"
    USEEMB = "USEEMB"
    RGBPRELIM = "RGBPRELIM"
    PRELIMUSAR = "PRELIMUSAR"
    PRELIMDATAS = "PRELIMDATAS"
    EMBYEAR = "EMBYEAR"
    EMBR2 = "EMBR2"
    MODEL = "MODEL"
    PREDRHO = "PREDRHO"
    OUTDIR = "OUTDIR"
    OUTPUT = "OUTPUT"

    def createInstance(self):
        return type(self)()

    def name(self):
        return "zonas_maturacao"

    def displayName(self):
        return "Zonas de maturação (óptico + radar)"

    def group(self):
        return "Colheita"

    def groupId(self):
        return "colheita"

    def shortHelpString(self):
        return (
            "Separa cada talhão em zonas RELATIVAS de maturação (quais partes entram primeiro "
            "em ponto de colheita). Não estima data.\n\n"
            "• Óptico (Sentinel-2): NDMI e NDRE (Landsat: só NDMI). "
            "NDVI (Sentinel-2 e Landsat) é só informativo, da cena principal: não altera as zonas. "
            "Valores baixos = planta mais seca/menos clorofila = mais adiantada.\n"
            "• Modo série (padrão): em vez de uma cena + algumas extras, combina TODAS as cenas limpas "
            "(Sentinel-2 e Landsat) dos últimos dias, cada uma calibrada contra as demais e pesada "
            "pela idade. A nuvem de hoje é atravessada pelo que foi visto em datas vizinhas, e talhões "
            "sem nenhuma cena boa (antes 'sem dados') passam a ser mapeados com cenas parciais. O "
            "resumo traz o teste de esconder a cena âncora (serie_val_rho) contra a melhor "
            "cena vizinha isolada (serie_val_rho_cena_unica).\n"
            "• Embedding Google (AlphaEarth, anual, 64 bandas): prior ESTÁTICO. Aprende, nos pixels "
            "com óptico, a prever o escore a partir dos componentes principais do embedding e só "
            "preenche lacuna se prever bem fora da amostra (validação espacial a 30 m, R² mínimo "
            "configurável). A habilidade (emb_r2_cv, emb_rho_cv) é registrada em todos os talhões, "
            "para testar se vale a pena. Tem prioridade sobre o radar quando passa.\n"
            "• Radar (proxy de biomassa): RVI, VH e razão VH/VV (média temporal em escala linear, "
            "agregada a 90 m) PREVEM o escore óptico onde há nuvem. O modelo é aprendido nos pixels "
            "com óptico e só entra se prever bem fora da amostra (validação cruzada espacial, R² "
            "mínimo configurável); senão a lacuna fica sem classe. Opcionalmente use o modelo de "
            "radar treinado em todos os talhões (modelo_radar.npz, pasta treino_modelo).\n"
            "• Auditoria visual por talhão: <id>_rgb_auditoria.tif (cor verdadeira composta com as "
            "mesmas cenas do mapa, realce relativo ao talhão), <id>_rgb_radar.tif (falsa-cor de "
            "radar), <id>_auditoria.png (painel com RGB, radar, escore, zonas e fonte do pixel) e "
            "mosaicos .vrt de todos os talhões carregados no projeto.\n"
            "• Datas por talhão: opcionalmente informe uma tabela (CSV, Excel ou camada) com o id do talhão, "
            "a data de início do plantio (começo da série de radar) e o início/fim da janela ideal. "
            "Com a tabela, SÓ os talhões listados são processados (os demais polígonos da camada são "
            "ignorados) e o início/fim gerais podem ficar vazios; valores vazios na tabela usam as datas "
            "gerais, se houver. Para processar também os talhões fora da tabela, marque a opção "
            "correspondente. Formatos: AAAA-MM-DD ou DD/MM/AAAA. Exemplo: exemplo_tabela_datas.csv.\n"
            "• Margem de busca: a faixa informada é o alvo. Se nenhuma cena limpa cair dentro "
            "dela, a busca amplia N dias antes (padrão 15) e poucos dias depois (padrão 3), e "
            "escolhe a cena mais próxima da faixa; o desvio em dias fica no meta.json e nos avisos. "
            "Cenas depois do fim da faixa podem pegar o talhão já colhido.\n\n"
            "Requer: biblioteca earthengine-api no Python do QGIS, conta/projeto do Earth Engine "
            "e autenticação feita (plugin Google Earth Engine ou ee.Authenticate()).\n\n"
            "Saídas: camada de zonas (classe 1 = mais adiantada); na pasta, por talhão: maturacao.tif "
            "(escore 0–1), classe.tif, fonte.tif, ndre/ndmi_composto.tif, ngrdi/ndmi/ndvi/ndre_prelim.tif, rgb_auditoria.tif, rgb_radar.tif e auditoria.png; "
            "mais resumo_talhoes.json e resultado_para_envio.zip (resumo + painéis, é só ele que "
            "precisa ser enviado). Insumos brutos só são mantidos se marcado.")

    def _add(self, param):
        """Registra o parâmetro; os técnicos vão para a seção recolhida 'Avançado' do diálogo."""
        visible = {self.INPUT, self.FIELD_ID, self.START, self.END, self.TABLE, self.T_ID,
                   self.T_PLANT, self.T_INI, self.T_FIM, self.PROJECT, self.NCLS, self.OUTDIR,
                   self.OUTPUT}
        if param.name() not in visible:
            param.setFlags(param.flags() | _FLAG_ADV)
        self.addParameter(param)

    def initAlgorithm(self, config=None):
        self._add(QgsProcessingParameterFeatureSource(
            self.INPUT, "Talhões (polígonos)", [_POLY_SRC]))
        self._add(QgsProcessingParameterField(
            self.FIELD_ID, "Campo do identificador do talhão", parentLayerParameterName=self.INPUT,
            type=_FIELD_ANY, defaultValue="TALHAO", optional=True))
        self._add(QgsProcessingParameterString(
            self.START, "Início da janela de interesse (AAAA-MM-DD) — pode ficar vazio se houver tabela de datas",
            defaultValue="", optional=True))
        self._add(QgsProcessingParameterString(
            self.END, "Fim da janela de interesse (AAAA-MM-DD) — pode ficar vazio se houver tabela de datas",
            defaultValue="", optional=True))
        self._add(QgsProcessingParameterNumber(
            self.BUFB, "Margem de busca ANTES da faixa (dias) — usada só se faltar cena limpa dentro dela",
            type=_NUM_INT, defaultValue=15, minValue=0, maxValue=60))
        self._add(QgsProcessingParameterNumber(
            self.BUFA, "Margem de busca DEPOIS da faixa (dias) — cuidado: o talhão pode já estar colhido",
            type=_NUM_INT, defaultValue=3, minValue=0, maxValue=15))
        self._add(QgsProcessingParameterString(
            self.SEASON, "Início da safra, para o pico do radar (AAAA-MM-DD)",
            defaultValue="2025-10-01"))
        self._add(QgsProcessingParameterFeatureSource(
            self.TABLE, "Tabela de datas por talhão (opcional: CSV/Excel/camada) — com ela, SÓ os "
            "talhões listados são processados", [_ANY_TABLE], optional=True))
        self._add(QgsProcessingParameterField(
            self.T_ID, "Tabela: campo do identificador do talhão",
            parentLayerParameterName=self.TABLE, type=_FIELD_ANY, optional=True))
        self._add(QgsProcessingParameterField(
            self.T_PLANT, "Tabela: campo da data de início do plantio (início do radar)",
            parentLayerParameterName=self.TABLE, type=_FIELD_ANY, optional=True))
        self._add(QgsProcessingParameterField(
            self.T_INI, "Tabela: campo do início da janela ideal",
            parentLayerParameterName=self.TABLE, type=_FIELD_ANY, optional=True))
        self._add(QgsProcessingParameterField(
            self.T_FIM, "Tabela: campo do fim da janela ideal",
            parentLayerParameterName=self.TABLE, type=_FIELD_ANY, optional=True))
        self._add(QgsProcessingParameterBoolean(
            self.INCL_OUT, "Com tabela: processar também os talhões que NÃO estão nela (usam as datas "
            "gerais acima, que então são obrigatórias)", defaultValue=False))
        self._add(QgsProcessingParameterString(
            self.PROJECT, "Projeto Google Cloud / Earth Engine", defaultValue="", optional=True))
        self._add(QgsProcessingParameterNumber(
            self.CLOUDP, "Probabilidade máx. de nuvem (s2cloudless, %)", type=_NUM_INT,
            defaultValue=40, minValue=5, maxValue=100))
        self._add(QgsProcessingParameterNumber(
            self.CSPLUS, "Cloud Score+ mínimo do pixel Sentinel-2 (0 desliga)", type=_NUM_DBL,
            defaultValue=gee_source.CS_MIN, minValue=0.0, maxValue=0.95))
        self._add(QgsProcessingParameterBoolean(
            self.NUVEMFIS, "Descartar pixel com valores impossíveis para lavoura (limites nos dois campos a seguir)",
            defaultValue=True))
        self._add(QgsProcessingParameterNumber(
            self.NUVNDVI, "Valores impossíveis: NDVI abaixo de", type=_NUM_DBL,
            defaultValue=gee_source.NUVEM_NDVI, minValue=0.0, maxValue=0.5))
        self._add(QgsProcessingParameterNumber(
            self.NUVNDMI, "Valores impossíveis: e NDMI ao mesmo tempo acima de", type=_NUM_DBL,
            defaultValue=gee_source.NUVEM_NDMI, minValue=-0.5, maxValue=1.0))
        self._add(QgsProcessingParameterNumber(
            self.MINFRAC, "Fração mínima de pixels limpos para escolher a cena óptica (0–1)",
            type=_NUM_DBL, defaultValue=0.6, minValue=0.05, maxValue=1.0))
        self._add(QgsProcessingParameterBoolean(
            self.USESERIE, "Modo série: combinar TODAS as cenas limpas dos últimos dias (Sentinel-2 + "
            "Landsat) em vez de uma cena + algumas extras", defaultValue=True))
        self._add(QgsProcessingParameterNumber(
            self.LOOKBACK, "Modo série: quantos dias ANTES do início da faixa entram na série",
            type=_NUM_INT, defaultValue=30, minValue=5, maxValue=90))
        self._add(QgsProcessingParameterNumber(
            self.MAXSER, "Modo série: máximo de cenas na série (mais cenas = download mais pesado "
            "no Earth Engine)", type=_NUM_INT, defaultValue=8, minValue=3, maxValue=16))
        self._add(QgsProcessingParameterNumber(
            self.SERTAU, "Modo série: meia-vida do peso por idade da cena (dias) — maior = cenas "
            "antigas pesam mais", type=_NUM_DBL, defaultValue=7.0, minValue=2.0, maxValue=30.0))
        self._add(QgsProcessingParameterString(
            self.REFDIA, "Modo série: dia de referência do peso (AAAA-MM-DD; vazio = data da cena principal)",
            defaultValue="", optional=True))
        self._add(QgsProcessingParameterString(
            self.DATAS_FORA, "Modo série: datas de imagens que ficam fora (AAAA-MM-DD, separadas por vírgula)",
            defaultValue="", optional=True))
        self._add(QgsProcessingParameterNumber(
            self.MINANCORA, "Modo série: % mínima de pixels limpos da imagem âncora (a mais recente que chega a ela; "
            "0 = escolha pela qualidade do motor antigo)", type=_NUM_DBL, defaultValue=0.0, minValue=0.0,
            maxValue=100.0))
        self._add(QgsProcessingParameterString(
            self.ANCORA, "Modo série: imagem âncora escolhida (AAAA-MM-DD); vazio = a regra de sempre (a mais recente com a "
            "% mínima de pixels limpos)", defaultValue="", optional=True))
        self._add(QgsProcessingParameterBoolean(
            self.USEEMB, "Embedding Google (AlphaEarth, anual, 64 bandas) como prior para completar "
            "lacunas — registra a habilidade em todos os talhões", defaultValue=True))
        self._add(QgsProcessingParameterBoolean(
            self.RGBPRELIM, "Buscar a imagem preliminar (Landsat tempo real / Sentinel-2 L1C) para o painel e a auditoria. "
            "Ela só entra nas zonas se o usuário marcar o botão no painel (sempre sinalizada com !)",
            defaultValue=True))
        self._add(QgsProcessingParameterBoolean(
            self.PRELIMUSAR, "Usar a imagem preliminar nas regiões mesmo com referência tratada (marcado no painel; "
            "sinalizado com !)", defaultValue=False))
        self._add(QgsProcessingParameterString(
            self.PRELIMDATAS, "Datas (AAAA-MM-DD, separadas por vírgula) das imagens preliminares marcadas; vazio = a mais "
            "recente", defaultValue="", optional=True))
        self._add(QgsProcessingParameterNumber(
            self.EMBYEAR, "Embedding: ano (0 = automático: ano do início da safra e os anteriores)",
            type=_NUM_INT, defaultValue=0, minValue=0, maxValue=2100))
        self._add(QgsProcessingParameterNumber(
            self.EMBR2, "Embedding: R² mínimo da previsão do óptico (validação espacial a 30 m)",
            type=_NUM_DBL, defaultValue=0.30, minValue=0.0, maxValue=1.0))
        self._add(QgsProcessingParameterBoolean(
            self.USELS, "Usar também Landsat 8/9 (HLS, 30 m) para completar a nuvem",
            defaultValue=True))
        self._add(QgsProcessingParameterNumber(
            self.MAXFILL, "Máx. de cenas extras para completar a nuvem", type=_NUM_INT,
            defaultValue=4, minValue=0, maxValue=8))
        self._add(QgsProcessingParameterBoolean(
            self.USERADAR, "Usar radar Sentinel-1 como proxy de biomassa para preencher nuvem",
            defaultValue=True))
        self._add(QgsProcessingParameterNumber(
            self.R2MIN, "Radar: R² mínimo da previsão do óptico (validação espacial a 90 m)",
            type=_NUM_DBL, defaultValue=0.30, minValue=0.0, maxValue=1.0))
        self._add(QgsProcessingParameterFile(
            self.MODEL, "Modelo de radar treinado em todos os talhões (modelo_radar.npz) — opcional",
            extension="npz", optional=True))
        self._add(QgsProcessingParameterNumber(
            self.PREDRHO, "Modelo de radar: concordância mínima (rho, blocos de 90 m) com o óptico "
            "limpo do próprio talhão", type=_NUM_DBL, defaultValue=0.30, minValue=0.0, maxValue=1.0))
        self._add(QgsProcessingParameterNumber(
            self.NCLS, "Número de zonas", type=_NUM_INT, defaultValue=3, minValue=2, maxValue=5))
        self._add(QgsProcessingParameterNumber(
            self.FEATHER, "Suavizar emendas entre cenas/preenchimentos (pixels; 0 = desliga)",
            type=_NUM_INT, defaultValue=6, minValue=0, maxValue=15))
        self._add(QgsProcessingParameterNumber(
            self.WNDMI, "Peso do NDMI no escore óptico (resto vai para o NDRE)", type=_NUM_DBL,
            defaultValue=0.5, minValue=0.0, maxValue=1.0))
        self._add(QgsProcessingParameterNumber(
            self.WLOSS, "Peso da 'perda desde o pico' no escore de radar (resto = queda recente)",
            type=_NUM_DBL, defaultValue=0.7, minValue=0.0, maxValue=1.0))
        self._add(QgsProcessingParameterNumber(
            self.EDGE, "Descartar a borda do talhão ao pontuar (m) — pixels de borda misturam "
            "solo/estrada e saem falsamente 'adiantados'", type=_NUM_INT, defaultValue=20,
            minValue=0, maxValue=60))
        self._add(QgsProcessingParameterBoolean(
            self.KEEPRAW, "Manter arquivos brutos de diagnóstico (óptico, radar, meta por talhão)",
            defaultValue=False))
        self._add(QgsProcessingParameterFolderDestination(
            self.OUTDIR, "Pasta de saída (rasters, metadados)"))
        self._add(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "Zonas de maturação", type=_POLY_SRC))

    # ------------------------------------------------------------------
    def _prelim_buscar(self, ee, tid, d, epsg, outdir, data, meta, t_end, feedback, datas=None):
        """0.28.1: imagem preliminar mais recente (GLI + RGB), depois da última tratada do mapa. Sempre buscada quando
        o recurso está ligado, para a auditoria mostrar a imagem mais nova; só vira zonas se o usuário marcar o botão no painel (0.29.6)."""
        try:
            spec = gee_source.fetch_gli_prelim(ee, tid, json.loads(d["geom"].asJson(7)), d["bbox"], epsg, outdir,
                                               rgb_prelim.ultima_tratada(meta), t_end, log=feedback.pushInfo, datas=datas)
            rr = raster_io.read_stack(spec, gee_source.PRELIM_BANDS) if spec else None
            if not rr:
                return self._prelim_cbers(tid, d, data, meta, t_end, feedback, datas)
            arrs, gt_g = rr[0], rr[1]
            shape = data["mask"].shape
            if arrs["GLI"].shape != shape:
                arrs = {k: raster_io.resample_nearest(v, gt_g, data["gt"], shape) for k, v in arrs.items()}
            arrs = rgb_prelim.limpar(arrs)
            dia = arrs["DIA"][np.isfinite(arrs["GLI"]) & data["mask"] & np.isfinite(arrs["DIA"])]
            datas_txt = ""
            if dia.size:
                import datetime as _dt
                f = lambda v: (_dt.date(1970, 1, 1) + _dt.timedelta(days=int(v))).strftime("%d/%m")
                lo, hi = f(dia.min()), f(dia.max())
                datas_txt = lo if lo == hi else "%s a %s" % (lo, hi)
            return dict(arrs, datas=datas_txt)
        except Exception as e:  # noqa: BLE001
            meta.setdefault("avisos", []).append("imagem preliminar não obtida: %s" % e)
            return self._prelim_cbers(tid, d, data, meta, t_end, feedback, datas)

    def _prelim_cbers(self, tid, d, data, meta, t_end, feedback, datas):
        """0.30.0: só com marcação do usuário e quando o Earth Engine não tem a data marcada: CBERS-4/4A (INPE, STAC aberto).
        NDVI e NGRDI de números digitais, sem correção atmosférica; nuvem e névoa marcadas por regra relativa ao talhão."""
        if not datas:
            return None
        try:
            ini, fim = min(datas), max(datas)
            ps = cbers.buscar(d["bbox"], ini, fim)
            for dia in sorted(datas, reverse=True):
                p = cbers.escolher(ps, dia)
                if p is None:
                    continue
                feedback.pushInfo("[%s] ! imagem preliminar CBERS (%s, %s) pelo catálogo do INPE" % (tid, p["sensor"], dia))
                r = cbers.ler_cena(p, data["gt"], data["wkt"], data["mask"].shape, data["mask"])
                if r is None:
                    meta.setdefault("avisos", []).append("! CBERS %s %s: quase nada do talhão dentro da cena" % (p["sensor"], dia))
                    continue
                import datetime as _dt
                r["datas"] = _dt.date.fromisoformat(dia).strftime("%d/%m") + " (%s)" % p["sensor"]
                meta.setdefault("avisos", []).append(
                    "! CBERS %s %s: NDVI/NGRDI de números digitais, sem correção atmosférica; %s%% do talhão marcado como nuvem/névoa "
                    "(regra relativa; confira o RGB)" % (p["sensor"], dia, r["pct_nuvem"]))
                return r
            return None
        except Exception as e:  # noqa: BLE001
            meta.setdefault("avisos", []).append("CBERS não obtido: %s" % e)
            return None

    def _rgb_prelim(self, res, tid, prelim, data, meta, ncls, feedback, kw=None):
        """Último recurso (0.28.0): sem referência tratada, zonas pelo GLI RGB da imagem preliminar.
        0.28.2: o GLI também é a referência para testar radar e embedding de novo (validação espacial); o que passa
        no teste entra no resultado final."""
        try:
            if kw is not None:
                try:
                    gli = prelim["GLI"]
                    with regra_zonas.regra_nova(kw.pop("refdia")) as of2:
                        novo = engine.classify_talhao(gli, gli, np.isfinite(gli) & data["mask"], kw.pop("rv_peak"),
                                                      kw.pop("rv_recent"), kw.pop("rv_prior"), kw.pop("core"), **kw)
                        of2.ajustar(novo, data["mask"])
                    if novo["stats"].get("modo") not in ("sem_dados", "vazio") and (novo["cls"] > 0).any():
                        novo = rgb_prelim.rotular(novo, data["mask"])
                        st = novo["stats"]
                        feedback.pushInfo("[%s] RGB preliminar como referência: %s (radar R²=%s, embedding R²=%s)" % (
                            tid, st.get("modo"), st.get("radar_r2_cv"), st.get("emb_r2_cv")))
                        return novo
                except Exception as e:  # noqa: BLE001
                    meta.setdefault("avisos", []).append("RGB preliminar como referência falhou (%s); usando só o GLI" % e)
            novo, info = rgb_prelim.aplicar(res, data["mask"], prelim["GLI"], ncls=ncls)
            if info is None:
                meta.setdefault("avisos", []).append("RGB preliminar: poucos pixels limpos na imagem preliminar")
                return res
            feedback.pushInfo("[%s] último recurso RGB preliminar: %s (rho=%s, %d px)" % (
                tid, "calibrado" if info["calibrado"] else "só RGB", info["rho"], info["n_gli"]))
            return novo
        except Exception as e:  # noqa: BLE001
            meta.setdefault("avisos", []).append("RGB preliminar não aplicado: %s" % e)
            return res

    @staticmethod
    def _indices_painel(data, compostos):
        """0.30.0: NDRE/NDMI da composição das imagens do mapa (ou da cena principal) e NDVI, para o painel de auditoria."""
        mask = data["mask"]
        usar = data["opt_valid"] & mask
        def pega(nome):
            a = (compostos or {}).get(nome)
            if a is None or getattr(a, "shape", None) != mask.shape:
                a = data.get(nome)
                a = None if a is None else np.where(usar, a, np.nan)
            return a
        out = {"NDRE": pega("ndre"), "NDMI": pega("ndmi")}
        if data.get("ndvi") is not None:
            out["NDVI"] = np.where(usar, data["ndvi"], np.nan)
        return {k: np.where(mask, v, np.nan) for k, v in out.items() if v is not None}

    def _audit(self, outdir, tid, data, res, meta, st, ncls, gt, wkt, feedback, rgb_paths, compostos=None):
        """RGB óptico composto, falsa-cor de radar e painel PNG (tudo relativo ao talhão)."""
        try:
            mask = data["mask"]
            H, W = mask.shape
            rgb_u8 = np.zeros((H, W, 3), np.uint8)
            rgb_ok = np.zeros((H, W), bool)
            rgb = data.get("rgb")
            if rgb is not None:
                rgb_u8, rgb_ok = audit.stretch_rgb(rgb["R"], rgb["G"], rgb["B"], mask)
                raster_io.write_rgb_tif(os.path.join(outdir, "%s_rgb_auditoria.tif" % tid),
                                        rgb_u8, rgb_ok, gt, wkt)
                rgb_paths["opt"].append(os.path.join(outdir, "%s_rgb_auditoria.tif" % tid))
            rad_u8 = np.zeros((H, W, 3), np.uint8)
            rad_ok = np.zeros((H, W), bool)
            ex = data.get("rad_extra") or {}
            if "VH_REC" in ex and "CR_REC" in ex:
                rad_u8, rad_ok = audit.radar_falsecolor(ex["VH_REC"], ex["CR_REC"], mask)
                raster_io.write_rgb_tif(os.path.join(outdir, "%s_rgb_radar.tif" % tid),
                                        rad_u8, rad_ok, gt, wkt)
                rgb_paths["rad"].append(os.path.join(outdir, "%s_rgb_radar.tif" % tid))
            info = ["Talhão %s" % tid,
                    "janela: %s a %s" % tuple(meta.get("janela", ["?", "?"])),
                    "cena principal: %s (%s), %s%% limpa" % (
                        meta.get("data_optico"), meta.get("sensor_optico", "S2"),
                        None if meta.get("frac_limpa_ref") is None
                        else round(100 * meta["frac_limpa_ref"])),
                    "cenas extras: %s" % (", ".join(meta.get("datas_preenchimento") or []) or "-"),
                    "RGB, ordem de prioridade: %s" % (
                        ", ".join("%d=%s" % (i + 1, d) for i, (d, _) in enumerate(
                            gee_source._picks_from_meta(meta))) if meta.get("data_optico") else "-"),
                    "S1: órbita %s, datas %s" % (meta.get("s1_orbita"),
                                                 meta.get("s1_datas_recentes")),
                    "modo: %s  rho óptico×radar: %s" % (st.get("modo"), st.get("rho")),
                    "óptico %s%%  radar %s%%" % (st.get("pct_optico"), st.get("pct_radar_cal")),
                    "origem do preenchimento (radar/embedding): %s" % st.get("radar_origem"),
                    "série: %s cenas, idade mediana %s d; teste esconder a referência: rho=%s "
                    "(melhor cena isolada: %s)" % (st.get("serie_cenas"), st.get("serie_idade_med_dias"),
                                                   st.get("serie_val_rho"),
                                                   st.get("serie_val_rho_cena_unica")),
                    "série: rho mediano entre cenas %s; %s%% do talhão só visto por cenas antigas; "
                    "referência: %s" % (st.get("serie_rho_pares_med"), st.get("serie_pct_fraca"),
                                        st.get("serie_ref_usada")),
                    "embedding %s: R2=%s rho=%s (%s%% do talhão)" % (
                        meta.get("embedding_ano"), st.get("emb_r2_cv"), st.get("emb_rho_cv"),
                        st.get("pct_embedding")),
                    "", "avisos:"]
            for a in (meta.get("avisos", []) + st.get("avisos", []))[:10]:
                info.append("- " + a[:230])
            pv = data.get("prelim")
            prelim_painel = None
            if pv is not None:
                p_u8, p_ok = audit.stretch_rgb(pv["R"], pv["G"], pv["B"], mask)
                if p_ok.any():
                    raster_io.write_rgb_tif(os.path.join(outdir, "%s_rgb_prelim.tif" % tid), p_u8, p_ok, gt, wkt)
                    rgb_paths["opt"].append(os.path.join(outdir, "%s_rgb_prelim.tif" % tid))
                for k, nome in rgb_prelim.INDICES_TIF:      # 0.29.3: NGRDI, NDMI, NDVI e NDRE da preliminar em .tif
                    arr = pv.get(k)
                    if arr is not None and np.isfinite(arr[mask]).any():
                        raster_io.write_tif(os.path.join(outdir, "%s_%s.tif" % (tid, nome)),
                                            np.where(mask, arr, np.nan), gt, wkt, nodata=raster_io.NODATA)
                controle = None
                if pv.get("nuvem") is not None:     # 0.30.0 CBERS: controle de nuvem/aerossol gravado em .tif e no painel
                    nuv = np.where(mask, pv["nuvem"], False)
                    raster_io.write_tif(os.path.join(outdir, "%s_cbers_nuvem.tif" % tid), nuv.astype(np.uint8), gt, wkt, nodata=255)
                    raster_io.write_tif(os.path.join(outdir, "%s_cbers_razao_azul_vermelho.tif" % tid),
                                        np.where(mask, pv["razao_br"], np.nan), gt, wkt, nodata=raster_io.NODATA)
                    rb, rg, rr_ = pv["rgb_bruto"]       # RGB inteiro (com nuvem) para conferir, sem tirar os pixels marcados
                    ok_t = mask & np.isfinite(rb) & np.isfinite(rg) & np.isfinite(rr_)
                    if ok_t.any():
                        full = np.stack([np.nan_to_num(rr_), np.nan_to_num(rg), np.nan_to_num(rb)], -1)
                        raster_io.write_rgb_tif(os.path.join(outdir, "%s_rgb_cbers_completo.tif" % tid),
                                                (np.clip(full, 0, 1) * 255).astype(np.uint8), ok_t, gt, wkt)
                        rgb_paths["opt"].append(os.path.join(outdir, "%s_rgb_cbers_completo.tif" % tid))
                    controle = {"nuvem": nuv, "razao": pv["razao_br"], "pct": pv.get("pct_nuvem"), "fonte": pv.get("fonte")}
                prelim_painel = {"rgb_u8": p_u8, "ok": p_ok, "gli": pv["GLI"], "ndvi": pv.get("NDVI"), "ndmi": pv.get("NDMI"),
                                 "controle": controle,
                                 "titulo": ("! RGB PRELIMINAR USADA (%s)" if st.get("prelim_forcada") else
                                            "RGB PRELIMINAR (%s)") % (pv.get("datas") or "?")}
            audit.make_panel(os.path.join(outdir, "%s_auditoria.png" % tid), tid, rgb_u8, rgb_ok,
                             rad_u8, rad_ok, res["M"], res["cls"], res["src"], mask, ncls, info, prelim=prelim_painel,
                             indices=self._indices_painel(data, compostos))
        except Exception as e:  # noqa: BLE001
            feedback.pushWarning("[%s] produtos de auditoria não gerados: %s" % (tid, e))

    def _mosaics(self, outdir, rgb_paths, context, feedback):
        try:
            from osgeo import gdal
            for key, nome in (("opt", "RGB auditoria (óptico composto)"),
                              ("rad", "RGB auditoria (radar falsa-cor)")):
                ps = rgb_paths.get(key) or []
                if not ps:
                    continue
                vrt = os.path.join(outdir, "mosaico_rgb_%s.vrt" % ("optico" if key == "opt" else "radar"))
                gdal.BuildVRT(vrt, ps)
                try:
                    from qgis.core import QgsProcessingContext
                    context.addLayerToLoadOnCompletion(
                        vrt, QgsProcessingContext.LayerDetails(nome, context.project(), nome))
                except Exception as e:  # noqa: BLE001
                    feedback.pushWarning("mosaico %s criado em %s, mas não carregado: %s" % (key, vrt, e))
        except Exception as e:  # noqa: BLE001
            feedback.pushWarning("mosaico RGB não gerado: %s" % e)

    # ------------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException("Camada de talhões inválida.")
        id_field = self.parameterAsString(parameters, self.FIELD_ID, context) or ""
        try:
            s_txt = (self.parameterAsString(parameters, self.START, context) or "").strip()
            e_txt = (self.parameterAsString(parameters, self.END, context) or "").strip()
            start = sel.parse_day(s_txt) if s_txt else None
            end = sel.parse_day(e_txt) if e_txt else None
            season = sel.parse_day(self.parameterAsString(parameters, self.SEASON, context))
        except ValueError:
            raise QgsProcessingException("Datas devem estar no formato AAAA-MM-DD.")
        # --- tabela de datas por talhão (opcional) ---------------------------
        dates_by_id = {}
        tbl = self.parameterAsSource(parameters, self.TABLE, context)
        if tbl is not None:
            f_id = self.parameterAsString(parameters, self.T_ID, context)
            f_pl = self.parameterAsString(parameters, self.T_PLANT, context)
            f_in = self.parameterAsString(parameters, self.T_INI, context)
            f_fi = self.parameterAsString(parameters, self.T_FIM, context)
            if not f_id or not (f_pl or f_in or f_fi):
                raise QgsProcessingException(
                    "Com a tabela de datas, informe o campo do identificador e pelo menos um campo "
                    "de data (plantio, início ou fim da janela).")
            names = tbl.fields().names()
            for fn in (f_id, f_pl, f_in, f_fi):
                if fn and fn not in names:
                    raise QgsProcessingException("Campo '%s' não existe na tabela." % fn)
            for r in tbl.getFeatures():
                try:
                    tid_t = sel.norm_id(r[f_id])
                    dates_by_id[tid_t] = tuple(
                        sel.parse_date_any(r[fn]) if fn else None for fn in (f_pl, f_in, f_fi))
                except ValueError as e:
                    raise QgsProcessingException("Tabela de datas, talhão %s: %s" % (r[f_id], e))
            if not dates_by_id:
                raise QgsProcessingException("A tabela de datas está vazia.")
            feedback.pushInfo("Tabela de datas: %d talhões." % len(dates_by_id))
        incl_out = self.parameterAsBool(parameters, self.INCL_OUT, context)
        only_table = bool(dates_by_id) and not incl_out
        if start is None or end is None:
            if not only_table:
                raise QgsProcessingException(
                    "Informe o início e o fim da janela, ou uma tabela de datas (com a opção de "
                    "processar talhões fora dela desmarcada).")
        elif not (season <= start <= end):
            raise QgsProcessingException("Use: início da safra ≤ início da janela ≤ fim da janela.")
        project = (self.parameterAsString(parameters, self.PROJECT, context) or "").strip() or None
        cloudp = self.parameterAsInt(parameters, self.CLOUDP, context)
        filtros = {"cs_min": self.parameterAsDouble(parameters, self.CSPLUS, context),
                   "fisico": self.parameterAsBool(parameters, self.NUVEMFIS, context),
                   "ndvi": self.parameterAsDouble(parameters, self.NUVNDVI, context),
                   "ndmi": self.parameterAsDouble(parameters, self.NUVNDMI, context)}
        feedback.pushInfo("Filtros de nuvem: s2cloudless > %d%%; Cloud Score+ mínimo %.2f%s; valores impossíveis: %s"
                          % (cloudp, filtros["cs_min"], " (desligado)" if not filtros["cs_min"] else "",
                             "sim" if filtros["fisico"] else "não"))
        minfrac = self.parameterAsDouble(parameters, self.MINFRAC, context)
        ncls = self.parameterAsInt(parameters, self.NCLS, context)
        w_ndmi = self.parameterAsDouble(parameters, self.WNDMI, context)
        w_loss = self.parameterAsDouble(parameters, self.WLOSS, context)
        use_ls = self.parameterAsBool(parameters, self.USELS, context)
        max_fill = self.parameterAsInt(parameters, self.MAXFILL, context)
        use_radar = self.parameterAsBool(parameters, self.USERADAR, context)
        keep_raw = self.parameterAsBool(parameters, self.KEEPRAW, context)
        edge_m = self.parameterAsInt(parameters, self.EDGE, context)
        r2_min = self.parameterAsDouble(parameters, self.R2MIN, context)
        use_serie = self.parameterAsBool(parameters, self.USESERIE, context)
        lookback = self.parameterAsInt(parameters, self.LOOKBACK, context)
        ser_tau = self.parameterAsDouble(parameters, self.SERTAU, context)
        refdia = (self.parameterAsString(parameters, self.REFDIA, context) or "").strip()
        min_anc = self.parameterAsDouble(parameters, self.MINANCORA, context)
        ancora_esc = (self.parameterAsString(parameters, self.ANCORA, context) or "").strip()
        datas_fora = {x.strip() for x in (self.parameterAsString(parameters, self.DATAS_FORA, context) or "").split(",")
                      if x.strip()}
        max_ser = self.parameterAsInt(parameters, self.MAXSER, context)
        feather = self.parameterAsInt(parameters, self.FEATHER, context)
        use_emb = self.parameterAsBool(parameters, self.USEEMB, context)
        emb_year = self.parameterAsInt(parameters, self.EMBYEAR, context)
        use_rgb_prelim = self.parameterAsBool(parameters, self.RGBPRELIM, context)
        forcar_prelim = self.parameterAsBool(parameters, self.PRELIMUSAR, context)
        datas_prelim = sorted({x.strip() for x in (self.parameterAsString(parameters, self.PRELIMDATAS, context)
                                                    or "").split(",") if x.strip()})
        emb_r2 = self.parameterAsDouble(parameters, self.EMBR2, context)
        pred_rho = self.parameterAsDouble(parameters, self.PREDRHO, context)
        model_path = (self.parameterAsFile(parameters, self.MODEL, context) or "").strip()
        model = None
        if model_path:
            try:
                model = forest.load_model(model_path)
            except Exception as e:  # noqa: BLE001
                raise QgsProcessingException("Modelo de radar ilegível (%s): %s" % (model_path, e))
            if model["meta"].get("features") != radar_features.FEATURES:
                raise QgsProcessingException(
                    "O modelo foi treinado com outras variáveis de radar; retreine com a mesma "
                    "versão do plugin (passo 2 em treino_modelo/).")
            feedback.pushInfo("Modelo de radar: %s talhões, %s linhas, validação %s" % (
                model["meta"].get("n_talhoes"), model["meta"].get("n_linhas"),
                model["meta"].get("validacao")))
        buf_b = self.parameterAsInt(parameters, self.BUFB, context)
        buf_a = self.parameterAsInt(parameters, self.BUFA, context)
        outdir = self.parameterAsString(parameters, self.OUTDIR, context)
        os.makedirs(outdir, exist_ok=True)

        # --- feições em WGS84 ------------------------------------------------
        wgs = QgsCoordinateReferenceSystem("EPSG:4326")
        xf = QgsCoordinateTransform(source.sourceCrs(), wgs, context.transformContext())
        feats = []
        for i, f in enumerate(source.getFeatures()):
            g = QgsGeometry(f.geometry())
            if g.isNull() or g.isEmpty():
                continue
            g.transform(xf)
            tid = sel.norm_id(f[id_field]) if id_field and id_field in f.fields().names() else "T%d" % (i + 1)
            c = g.centroid().asPoint()
            bb = g.boundingBox()
            feats.append(dict(tid=tid, geom=g, lon=c.x(), lat=c.y(),
                              bbox=(bb.xMinimum(), bb.yMinimum(), bb.xMaximum(), bb.yMaximum())))
        if not feats:
            raise QgsProcessingException("Nenhum talhão com geometria válida.")
        seen = set()
        for d in feats:                       # ids repetidos viram únicos
            base, k = d["tid"], 2
            while d["tid"] in seen:
                d["tid"] = "%s_%d" % (base, k)
                k += 1
            seen.add(d["tid"])
        if only_table:                        # com tabela, só os talhões listados
            keep = [d for d in feats if d["tid"] in dates_by_id]
            miss = sorted(set(dates_by_id) - {d["tid"] for d in feats})
            feedback.pushInfo("Tabela: %d talhões; %d encontrados na camada; %d talhões da camada fora "
                              "da tabela NÃO serão processados." % (
                                  len(dates_by_id), len(keep), len(feats) - len(keep)))
            if miss:
                feedback.pushWarning("Na tabela, mas não na camada (%d): %s%s" % (
                    len(miss), ", ".join(miss[:30]), " …" if len(miss) > 30 else ""))
            if not keep:
                raise QgsProcessingException(
                    "Nenhum talhão da tabela foi encontrado na camada. Confira o campo do identificador "
                    "da camada e o da tabela (os ids devem ser iguais).")
            feats = keep
        lon_m = sum(d["lon"] for d in feats) / len(feats)
        lat_m = sum(d["lat"] for d in feats) / len(feats)
        epsg = sel.utm_epsg(lon_m, lat_m)
        feedback.pushInfo("Grade de trabalho: UTM EPSG:%d, 10 m. Janela %s a %s; safra desde %s."
                          % (epsg, start or "(da tabela)", end or "(da tabela)", season))

        # --- Earth Engine ----------------------------------------------------
        try:
            ee = gee_source.init_ee(project)
        except gee_source.GeeError as e:
            raise QgsProcessingException(str(e))

        fields = QgsFields()
        for n, k in (("TALHAO", "s"), ("CLASSE", "i"), ("ROTULO", "s"), ("AREA_HA", "d"),
                     ("NDMI_MED", "d"), ("NDRE_MED", "d"), ("RVI_FRAC", "d"), ("PCT_OPT", "d"),
                     ("MODO", "s"), ("RHO", "d"), ("DT_OPT", "s"), ("DT_S1", "s"), ("AVISOS", "s"),
                     ("NDVI_MED", "d"), ("REGIAO", "s"), ("AVISO_AREA", "s")):
            fields.append(_make_field(n, k))
        out_crs = QgsCoordinateReferenceSystem("EPSG:%d" % epsg)
        sink, dest_id = self.parameterAsSink(parameters, self.OUTPUT, context, fields,
                                             _WKB_MULTIPOLY, out_crs)
        if sink is None:
            raise QgsProcessingException("Não foi possível criar a camada de saída.")

        resumo = {}
        n_ok = 0
        rgb_paths = {"opt": [], "rad": []}
        for idx, d in enumerate(feats):
            if feedback.isCanceled():
                break
            tid = d["tid"]
            t_season, t_start, t_end, bad = sel.resolve_dates(dates_by_id, tid, season, start, end)
            if dates_by_id and tid not in dates_by_id and incl_out:
                feedback.pushWarning("[%s] fora da tabela de datas: usando as datas gerais" % tid)
            if bad:
                feedback.pushWarning("Talhão %s ignorado: %s" % (tid, bad))
                resumo[tid] = {"erro": bad}
                feedback.setProgress(100.0 * (idx + 1) / len(feats))
                continue
            feedback.pushInfo("— Talhão %s (%d/%d): plantio %s, janela %s a %s" % (
                tid, idx + 1, len(feats), t_season, t_start, t_end))
            try:
                fetched = gee_source.fetch_talhao(
                    ee, tid, json.loads(d["geom"].asJson(7)), d["bbox"], epsg, outdir,
                    t_start, t_end, t_season, cloud_prob_max=cloudp, min_frac=minfrac,
                    log=feedback.pushInfo, use_landsat=use_ls, max_fill=max_fill,
                    buf_before=buf_b, buf_after=buf_a, use_radar=use_radar,
                    use_model=model is not None, use_serie=use_serie, lookback=lookback, filtros=filtros,
                    serie_max=max_ser, tau=ser_tau, use_emb=use_emb, emb_year=emb_year)
                data = raster_io.load_inputs(fetched, gee_source.OPT_BANDS, gee_source.RAD_BANDS,
                                             gee_source.RGB_BANDS, radar_features.FEATURES,
                                             serie_bands=gee_source.serie_bands,
                                             emb_bands=gee_source.EMB_BANDS)
            except Exception as e:  # noqa: BLE001
                feedback.pushWarning("Talhão %s ignorado: %s" % (tid, e))
                resumo[tid] = {"erro": str(e)}
                feedback.setProgress(100.0 * (idx + 1) / len(feats))
                continue
            if data is None:
                feedback.pushWarning("Talhão %s sem nenhum dado Sentinel na janela." % tid)
                resumo[tid] = {"erro": "sem dados"}
                feedback.setProgress(100.0 * (idx + 1) / len(feats))
                continue

            rad_pred = None
            if model is not None and data.get("radfeat"):
                try:
                    fb = data["radfeat"]["bands"]
                    Xf = np.stack([fb[k].ravel() for k in radar_features.FEATURES], axis=1)
                    p30 = forest.predict(model, Xf).reshape(next(iter(fb.values())).shape)
                    rad_pred = raster_io.resample_nearest(p30, data["radfeat"]["gt"], data["gt"],
                                                          data["mask"].shape)
                except Exception as e:  # noqa: BLE001
                    feedback.pushWarning("[%s] previsão do modelo de radar falhou: %s" % (tid, e))

            edge_px = int(round(edge_m / max(abs(data["gt"][1]), 1e-6)))
            core = engine.erode_mask(data["mask"], edge_px) if edge_px > 0 else data["mask"]
            if edge_px > 0 and core.sum() < 0.2 * data["mask"].sum():
                core, edge_px = data["mask"], 0       # talhão estreito: não corta a borda
            n_thin = 0
            try:
                sc0, ok0 = engine.optical_score(data["ndre"], data["ndmi"],
                                                data["opt_valid"] & core, w_ndmi)
                thin = engine.thin_outliers(sc0, ok0)
                n_thin = int(thin.sum())
                if n_thin >= 100:
                    core = core & ~thin
                    edge_px = max(edge_px, 3)
            except Exception as e:  # noqa: BLE001
                feedback.pushWarning("[%s] detecção de estrada/trilha falhou: %s" % (tid, e))
            meta0 = fetched["meta"]
            serie = None
            prelim_cena = None
            if forcar_prelim and data.get("serie") and data["serie"]["scenes"]:
                # 0.29.4/0.29.5: a preliminar só entra no índice (cena da série, com "!") se o usuário marcou o botão no painel
                data["prelim"] = self._prelim_buscar(ee, tid, d, epsg, outdir, data, meta0, t_end, feedback,
                                                     datas=datas_prelim if forcar_prelim else None)
                data["prelim_tentada"] = True
                prelim_cena = rgb_prelim.cena_serie(data["prelim"], data["mask"])
            fora_rot_tid, ordem_fontes_fim = [], None
            if data.get("serie") and data["serie"]["scenes"]:
                scs = data["serie"]["scenes"]
                ri0, fora_rot = meta0.get("serie_ref_idx"), []
                if refdia:  # regra nova: nada antes do início da janela; imagem retirada pela queda de NDVI também sai
                    scs, ri0, _ = regra_zonas.filtrar_cenas(scs, regra_zonas.datas_antes(scs, t_start), ri0)
                    ordem_fontes_fim = sel.day_num(t_end)
                if refdia and datas_fora:
                    scs, ri0, fora_rot = regra_zonas.filtrar_cenas(scs, datas_fora, ri0)
                    fora_rot_tid = list(fora_rot)
                    if fora_rot:
                        feedback.pushInfo("[%s] imagens fora das zonas (queda de NDVI): %s" % (tid, ", ".join(fora_rot)))
                for sc_ in scs:
                    sc_["day"] = sel.day_num(sc_["date"])
                if prelim_cena is not None and (not refdia or prelim_cena["date"] >= t_start):
                    prelim_cena["day"] = sel.day_num(prelim_cena["date"])
                    scs = list(scs) + [prelim_cena]
                else:
                    prelim_cena = None
                if refdia and not scs:
                    feedback.pushWarning("Talhão %s ignorado: todas as imagens da janela ficaram de fora (queda de NDVI ou "
                                         "antes do início)." % tid)
                    resumo[tid] = {"erro": "todas as imagens da janela ficaram de fora"}
                    feedback.setProgress(100.0 * (idx + 1) / len(feats))
                    continue
                ri = ri0
                main_label = None
                if meta0.get("data_optico"):
                    main_label = (meta0["data_optico"] if meta0.get("sensor_optico", "S2") == "S2"
                                  else "%s Landsat" % meta0["data_optico"])
                main_idx = None
                if main_label is not None:
                    main_idx = next((i for i, x in enumerate(scs) if x.get("label") == main_label),
                                    None)
                center_ = scs[main_idx]["day"] if main_idx is not None else None
                if refdia:  # regra nova das zonas: o peso conta a distância ao limite normal, não à cena principal
                    center_ = sel.day_num(refdia)
                serie = {"scenes": scs, "ref_index": ri, "tau": ser_tau, "w_min": 0.12,
                         "center_day": center_,
                         "ref_day": scs[ri]["day"] if ri is not None else sel.day_num(
                             meta0.get("serie_ref") or meta0["data_optico"]),
                         "main_label": main_label, "main_index": main_idx}
            emb_feats, emb_var = None, None
            if data.get("emb"):
                try:
                    emb_feats, emb_var = engine.embedding_components(data["emb"], core, n_pc=6)
                    emb_feats = emb_feats or None
                except Exception as e:  # noqa: BLE001
                    feedback.pushWarning("[%s] componentes do embedding falharam: %s" % (tid, e))
            # Radar: o que importa é QUÃO PERTO da janela está a última passagem Sentinel-1, não
            # quantas existem. Uma passagem a <= _S1_MAX_DT dias da janela já mostra o padrão
            # espacial atual (o ajuste ao óptico, validado fora da amostra, decide se serve). Uma
            # passagem de meses antes descreve outro estado da lavoura e é ignorada.
            rv_peak, rv_recent, rv_prior = data["rvi_peak"], data["rvi_recent"], data["rvi_prior"]
            s1_dates = meta0.get("s1_datas_recentes") or []
            win_day = sel.day_num(meta0["janela"][1]) if meta0.get("janela") else None
            radar_ok = True
            if s1_dates and win_day is not None:
                dt_s1 = abs(sel.day_num(s1_dates[-1]) - win_day)
                radar_ok = dt_s1 <= _S1_MAX_DT
            if not radar_ok:
                rv_peak = rv_recent = rv_prior = np.full(data["ndre"].shape, np.nan, np.float32)
                data["rad_extra"] = None
                rad_pred = None
            with regra_zonas.regra_nova(bool(refdia)) as ordem_fontes:  # regra nova: discordante fora; radar antes do embedding
                ordem_fontes.fim_dia = ordem_fontes_fim
                ordem_fontes.min_ancora = min_anc if refdia and min_anc > 0 else None
                ordem_fontes.ancora_data = ancora_esc if refdia and ancora_esc else None
                res = engine.classify_talhao(
                    data["ndre"], data["ndmi"], data["opt_valid"],
                    rv_peak, rv_recent, rv_prior, core,
                    ncls=ncls, w_ndmi=w_ndmi, w_loss=w_loss,
                    fills=data.get("fills"), fill_labels=fetched["meta"].get("datas_preenchimento"),
                    radar_mode="proxy", r2_min=r2_min, rad_extra=data.get("rad_extra"),
                    rad_pred=rad_pred, pred_rho_min=pred_rho, serie=serie, emb=emb_feats,
                    emb_r2_min=emb_r2, feather_px=feather, blend_px=feather)
                ordem_fontes.retiradas = fora_rot_tid
                ordem_fontes.ajustar(res, data["mask"])
            if not radar_ok:
                res["stats"].setdefault("avisos", []).append(
                    "radar ignorado: a passagem Sentinel-1 mais próxima (%s) está a %d dias da janela "
                    "(máx. %d); o radar não descreve o estado atual da lavoura"
                    % (s1_dates[-1], dt_s1, _S1_MAX_DT))
            if prelim_cena is not None:
                usada = prelim_cena["label"] in (res["stats"].get("imagens_usadas") or [])
                res = rgb_prelim.sinalizar_no_indice(res, prelim_cena["label"], [prelim_cena["date"]], usada)
                feedback.pushInfo("[%s] ! preliminar no índice: %s (%s)" % (
                    tid, prelim_cena["label"], "usada" if usada else "descartada"))
            if use_rgb_prelim or forcar_prelim:
                if not data.get("prelim_tentada"):
                    data["prelim"] = self._prelim_buscar(ee, tid, d, epsg, outdir, data, fetched["meta"], t_end, feedback,
                                                         datas=datas_prelim if forcar_prelim else None)
                if forcar_prelim and data["prelim"] is None:
                    fetched["meta"].setdefault("avisos", []).append(
                        "! imagem preliminar marcada no painel não foi usada: não achei cena limpa nas datas %s"
                        % (", ".join(datas_prelim) or "da janela"))
                forcada = forcar_prelim and data["prelim"] is not None
                if data["prelim"] is not None and forcada:     # 0.29.6: preliminar só entra com a marcação do usuário no painel
                    rho_c, n_c = (rgb_prelim.concordancia(res, data["mask"], data["prelim"]["GLI"])
                                  if forcada else (None, 0))
                    kw_p = dict(refdia=bool(refdia), rv_peak=rv_peak, rv_recent=rv_recent, rv_prior=rv_prior, core=core,
                                ncls=ncls, w_ndmi=w_ndmi, w_loss=w_loss, radar_mode="proxy", r2_min=r2_min,
                                rad_extra=data.get("rad_extra"), rad_pred=rad_pred, pred_rho_min=pred_rho,
                                emb=emb_feats, emb_r2_min=emb_r2, feather_px=feather, blend_px=feather)
                    res = self._rgb_prelim(res, tid, data["prelim"], data, fetched["meta"], ncls, feedback, kw_p)
                    if forcada:
                        res = rgb_prelim.sinalizar_forcada(res, datas_prelim, rho_c, n_c)
                        feedback.pushInfo("[%s] ! imagem preliminar usada por marcação (%s): concordância com o mapa "
                                          "tratado rho=%s (%s, %d px)" % (
                                              tid, ", ".join(datas_prelim) or "mais recente", rho_c,
                                              rgb_prelim.classe_concordancia(rho_c), n_c))
            if emb_var is not None:
                res["stats"]["emb_var_expl"] = round(float(emb_var), 3)
            if edge_px > 0:
                res = engine.extend_to_edge(res, data["mask"], edge_px)
            st = res["stats"]
            st.update(engine.talhao_stats(data["ndre"], data["ndmi"], data["opt_valid"],
                                          data["mask"], ndvi=data.get("ndvi")))
            # Regra do Márcio (0.21.2): a imagem principal vale sozinha se cobrir 90% ou mais do talhão; se não,
            # NDRE e NDMI do resumo vêm da composição das imagens usadas (o NDVI continua o da imagem principal).
            _comp = getattr(ordem_fontes, "compostos", None) if refdia else None   # ordem_fontes é criada a cada talhão (with acima)
            st["medias_origem"] = medias_resumo.escolher(st.get("opt_frac_principal"), min_anc if refdia else 0, _comp, data["mask"])
            if st["medias_origem"] == "composicao":
                st.update(medias_resumo.stats_composto(_comp, data["mask"]))
            if n_thin >= 100:
                st.setdefault("avisos", []).append(
                    "%d px de feição estreita no extremo 'adiantado' (estrada, trilha, carreador "
                    "ou ruído) tratados como vizinhança no ranking" % n_thin)
            meta = fetched["meta"]
            if meta.get("data_optico"):
                dp = meta.setdefault("datas_preenchimento", [])
                for lab in st.get("cenas_preenchimento") or []:
                    if lab not in dp:
                        dp.append(lab)
                try:
                    spec = gee_source.fetch_rgb(
                        ee, tid, json.loads(d["geom"].asJson(7)), d["bbox"], epsg, outdir, meta,
                        st.get("cenas_preenchimento"), t_start, t_end, cloudp, buf_b, buf_a,
                        log=feedback.pushInfo, filtros=filtros,
                        usadas=st.get("imagens_usadas") if refdia else None)
                    rr = raster_io.read_stack(spec, gee_source.RGB_BANDS) if spec else None
                    if rr and next(iter(rr[0].values())).shape == data["mask"].shape:
                        data["rgb"] = rr[0]
                        fetched["rgb"] = spec
                    else:
                        meta.setdefault("avisos", []).append("RGB de auditoria não exportado")
                except Exception as e:  # noqa: BLE001
                    meta.setdefault("avisos", []).append("RGB de auditoria não exportado: %s" % e)
            for a in meta.get("avisos", []) + st.get("avisos", []):
                feedback.pushWarning("[%s] %s" % (tid, a))
            feedback.pushInfo("[%s] modo=%s  óptico=%s%%  radar calibrado=%s%%  radar puro=%s%%  rho=%s"
                              % (tid, st.get("modo"), st.get("pct_optico"), st.get("pct_radar_cal"),
                                 st.get("pct_radar_puro"), st.get("rho")))
            if st.get("modo") in ("sem_dados", "vazio"):
                resumo[tid] = _slim(st, meta)
                continue

            gt, wkt = data["gt"], data["wkt"]
            raster_io.write_tif(os.path.join(outdir, "%s_maturacao.tif" % tid),
                                res["M"], gt, wkt, nodata=raster_io.NODATA)
            raster_io.write_tif(os.path.join(outdir, "%s_classe.tif" % tid),
                                res["cls"], gt, wkt, nodata=0)
            raster_io.write_tif(os.path.join(outdir, "%s_fonte.tif" % tid),
                                res["src"], gt, wkt, nodata=0)

            self._audit(outdir, tid, data, res, meta, st, ncls, gt, wkt, feedback, rgb_paths,
                        compostos=getattr(ordem_fontes, "compostos", None) if refdia else None)

            pix_area = abs(gt[1] * gt[5])
            summ = engine.class_summary(res, data["ndre"], data["ndmi"], data["rvi_peak"],
                                        data["rvi_recent"], pix_area, ncls, ndvi=data.get("ndvi"))
            if data.get("ndvi") is not None:
                try:    # NDVI da cena principal, só nos pixels limpos (os mesmos do NDRE/NDMI)
                    usar = data["opt_valid"] & data["mask"]
                    if np.isfinite(data["ndvi"][usar]).any():
                        raster_io.write_tif(os.path.join(outdir, "%s_ndvi.tif" % tid),
                                            np.where(usar, data["ndvi"], np.nan), gt, wkt,
                                            nodata=raster_io.NODATA)
                except Exception as e:  # noqa: BLE001
                    feedback.pushWarning("[%s] NDVI (informativo) não gravado: %s" % (tid, e))
            comp_idx = getattr(ordem_fontes, "compostos", None) if refdia else None
            if comp_idx:   # regra nova: NDRE e NDMI das imagens usadas no mapa (e não só os da cena principal)
                for nome in ("ndre", "ndmi"):
                    try:
                        arr = comp_idx.get(nome)
                        if arr is not None and arr.shape == data["mask"].shape and np.isfinite(arr[data["mask"]]).any():
                            raster_io.write_tif(os.path.join(outdir, "%s_%s_composto.tif" % (tid, nome)),
                                                np.where(data["mask"], arr, np.nan), gt, wkt, nodata=raster_io.NODATA)
                    except Exception as e:  # noqa: BLE001
                        feedback.pushWarning("[%s] %s composto não gravado: %s" % (tid, nome.upper(), e))
            if not comp_idx:    # 0.29.3: sem composição das imagens do mapa, grava ao menos NDRE/NDMI da cena principal
                for nome in ("ndre", "ndmi"):
                    try:
                        arr = data.get(nome)
                        usar = data["opt_valid"] & data["mask"]
                        if arr is not None and arr.shape == data["mask"].shape and np.isfinite(arr[usar]).any():
                            raster_io.write_tif(os.path.join(outdir, "%s_%s_principal.tif" % (tid, nome)),
                                                np.where(usar, arr, np.nan), gt, wkt, nodata=raster_io.NODATA)
                    except Exception as e:  # noqa: BLE001
                        feedback.pushWarning("[%s] %s da cena principal não gravado: %s" % (tid, nome.upper(), e))
            polys = raster_io.polygonize_classes(res["cls"], gt, wkt)
            rho = st.get("rho")
            for c, wkts in sorted(polys.items()):
                geoms = [QgsGeometry.fromWkt(w) for w in wkts]
                geom = QgsGeometry.collectGeometry(geoms)
                if geom.isNull():
                    continue
                sm = summ.get(c, {})
                ft = QgsFeature(fields)
                ft.setGeometry(geom)
                ft.setAttributes([
                    d["tid"], int(c), class_label(c, ncls), sm.get("area_ha"),
                    sm.get("ndmi_med"), sm.get("ndre_med"), sm.get("rvi_frac_med"),
                    sm.get("pct_optico"), st.get("modo"), rho if rho is not None else None,
                    meta.get("data_optico"),
                    (meta.get("s1_datas_recentes") or [None])[-1],
                    "; ".join(meta.get("avisos", []) + st.get("avisos", [])),  # texto inteiro
                    sm.get("ndvi_med"),
                    regioes.nome(c), regioes.aviso_area(sm.get("area_ha")),
                ])
                sink.addFeature(ft)
            resumo[tid] = _slim(st, meta)
            if not keep_raw:
                _cleanup(fetched, outdir, tid)
            n_ok += 1
            feedback.setProgress(100.0 * (idx + 1) / len(feats))

        self._mosaics(outdir, rgb_paths, context, feedback)
        with open(os.path.join(outdir, "resumo_talhoes.json"), "w", encoding="utf-8") as fh:
            json.dump(resumo, fh, ensure_ascii=False, indent=1, default=str)
        try:
            feedback.pushInfo("Para me enviar: %s" % _zip_envio(outdir))
        except Exception as e:  # noqa: BLE001
            feedback.pushWarning("zip de envio não gerado: %s" % e)
        if n_ok == 0:
            raise QgsProcessingException("Nenhum talhão foi processado. Veja os avisos acima.")

        try:
            styler = _Styler(ncls)
            _POSTPROCESSORS.append(styler)
            if context.willLoadLayerOnCompletion(dest_id):
                context.layerToLoadOnCompletionDetails(dest_id).setPostProcessor(styler)
        except Exception as e:  # noqa: BLE001
            feedback.pushWarning("estilo automático indisponível: %s" % e)
        return {self.OUTPUT: dest_id, self.OUTDIR: outdir}
