# -*- coding: utf-8 -*-
"""Compara o mapa gerado sob consulta com o número salvo. Nunca altera o salvo."""


def comparar(salvo, recalculado, tolerancia=0.01):
    """salvo / recalculado: {'amp_ndre':..., 'amp_ndmi':...}"""
    itens, situacao = {}, "confere"
    for k in ("amp_ndre", "amp_ndmi"):
        a, b = salvo.get(k), recalculado.get(k)
        if a is None or b is None:
            situacao = "sem_comparacao"
            continue
        dif = round(b - a, 4)
        itens[k] = {"salvo": a, "mapa": round(b, 4), "diferenca": dif}
        if abs(dif) > tolerancia and situacao == "confere":
            situacao = "diverge"
    return {"situacao": situacao, "tolerancia": tolerancia, "itens": itens}


NODATA = -9999.0


def preparar_tif(origem, destino):
    """Grava NDRE e NDMI com NoData declarado, usando a banda VALIDO.
    Devolve o número de pixels válidos."""
    import numpy as np
    from osgeo import gdal
    ds = gdal.Open(origem)
    if ds is None or ds.RasterCount < 3:
        raise ValueError("GeoTIFF sem a banda de pixels válidos.")
    bandas = [ds.GetRasterBand(i).ReadAsArray().astype("float32") for i in (1, 2)]
    valido = ds.GetRasterBand(3).ReadAsArray() > 0.5
    for a in bandas:
        valido &= np.isfinite(a) & (a >= -1) & (a <= 1)
    saida = gdal.GetDriverByName("GTiff").Create(destino, ds.RasterXSize, ds.RasterYSize, 2, gdal.GDT_Float32)
    saida.SetGeoTransform(ds.GetGeoTransform())
    saida.SetProjection(ds.GetProjection())
    for i, (a, nome) in enumerate(zip(bandas, ("NDRE", "NDMI")), 1):
        b = saida.GetRasterBand(i)
        b.SetNoDataValue(NODATA)
        b.SetDescription(nome)
        b.WriteArray(np.where(valido, a, NODATA).astype("float32"))
    saida.FlushCache()
    saida = ds = None
    return int(valido.sum())


def amplitudes_do_tif(caminho):
    import numpy as np
    from osgeo import gdal
    ds = gdal.Open(caminho)
    saida = {}
    for banda, nome in ((1, "amp_ndre"), (2, "amp_ndmi")):
        a = ds.GetRasterBand(banda).ReadAsArray().astype("float64")
        a = a[np.isfinite(a) & (a > -1.01) & (a < 1.01)]
        saida[nome] = float(np.percentile(a, 90) - np.percentile(a, 10)) if a.size else None
    ds = None
    return saida
