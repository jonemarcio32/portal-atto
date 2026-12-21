# -*- coding: utf-8 -*-
"""Leitura da planilha de talhões (CSV, TSV ou XLSX) e mapeamento de colunas."""
import csv
import datetime as dt
import io
import re
import unicodedata

CAMPOS = [
    # chave, rótulo, obrigatório, aceita valor fixo, nomes prováveis
    ("talhao", "Talhão", True, False, ["talhao"]),
    ("safra", "Safra", False, True, ["safra"]),
    ("cultura", "Cultura", False, True, ["cultura"]),
    ("cultivar", "Cultivar (variedade)", False, True, ["cultivar", "variedade"]),
    ("plantio", "Data de plantio", False, False, ["plantio", "datainicio", "dataplantio"]),
    ("emergencia", "Data de emergência", False, False, ["emergencia", "dataemergencia"]),
    ("ciclo", "Ciclo (dias)", True, True, ["ciclocalc", "ciclo"]),
    ("fazenda", "Fazenda", False, False, ["fazenda"]),
]


def normalizar(texto):
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def chave_talhao(v):
    """'0012', 12 e 12.0 viram '12'."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str("" if v is None else v).strip()
    if re.match(r"^\d+\.0+$", s):
        s = s.split(".")[0]
    if s.isdigit():
        s = str(int(s))
    return s


def ler_tabela(caminho):
    """Devolve (colunas, linhas), linhas como dicionários."""
    if caminho.lower().endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
        except ImportError:
            raise ValueError("openpyxl não está disponível neste QGIS. Salve a planilha como CSV.")
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
        dados = [list(r) for r in wb.active.iter_rows(values_only=True)]
        wb.close()
    else:
        with open(caminho, "rb") as f:
            bruto = f.read()
        if bruto[:2] in (b"\xff\xfe", b"\xfe\xff"):
            texto = bruto.decode("utf-16")
        else:
            try:
                texto = bruto.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = bruto.decode("cp1252")
        primeira = texto.split("\n", 1)[0]
        sep = max(["\t", ";", ","], key=primeira.count)
        dados = list(csv.reader(io.StringIO(texto, newline=""), delimiter=sep))
    if not dados:
        raise ValueError("Planilha vazia.")
    colunas = [str(c).strip() if c is not None else "" for c in dados[0]]
    linhas = []
    for r in dados[1:]:
        if not any(str(c).strip() for c in r if c is not None):
            continue
        linhas.append({colunas[i]: (r[i] if i < len(r) else None) for i in range(len(colunas))})
    return colunas, linhas


def sugerir_mapeamento(colunas):
    norm = {normalizar(c): c for c in colunas if c}
    saida = {}
    for chave, _r, _o, _f, nomes in CAMPOS:
        for n in nomes:
            if n in norm:
                saida[chave] = norm[n]
                break
    return saida


def ler_data(v):
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip().split(" ")[0]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError("data não reconhecida: %r" % v)


def montar_cadastro(linhas, mapeamento, fixos=None):
    """mapeamento: campo -> coluna; fixos: campo -> valor único para todas as linhas.
    Devolve (cadastro por talhão, lista de problemas)."""
    fixos = fixos or {}
    cad, problemas, repetidos = {}, [], set()

    def valor(linha, campo):
        col = mapeamento.get(campo)
        if col:
            v = linha.get(col)
            if v is not None and str(v).strip() != "":
                return v
        v = fixos.get(campo)
        return v if v not in (None, "") else None

    for n, linha in enumerate(linhas, start=2):
        t = chave_talhao(valor(linha, "talhao"))
        if not t:
            problemas.append("Linha %d: sem número de talhão." % n)
            continue
        if t in cad or t in repetidos:
            repetidos.add(t)
            cad.pop(t, None)
            problemas.append("Linha %d: talhão %s repetido; todas as linhas dele foram retiradas." % (n, t))
            continue
        try:
            plantio = ler_data(valor(linha, "plantio"))
            emerg = ler_data(valor(linha, "emergencia"))
        except ValueError as e:
            problemas.append("Linha %d (talhão %s): %s." % (n, t, e))
            continue
        try:
            ciclo = int(round(float(str(valor(linha, "ciclo")).replace(",", "."))))
        except (ValueError, TypeError, OverflowError):
            problemas.append("Linha %d (talhão %s): ciclo ausente ou inválido." % (n, t))
            continue
        if not 20 <= ciclo <= 400:
            problemas.append("Linha %d (talhão %s): ciclo %d fora de 20 a 400 dias." % (n, t, ciclo))
            continue
        if plantio is None and emerg is None:
            problemas.append("Linha %d (talhão %s): sem plantio e sem emergência." % (n, t))
            continue
        reg = {"talhao": t, "plantio": plantio, "emergencia_informada": emerg, "ciclo": ciclo}
        for campo in ("safra", "cultura", "cultivar", "fazenda"):
            v = valor(linha, campo)
            reg[campo] = str(v).strip() if v is not None else ""
        cad[t] = reg
    return cad, problemas
