"""Regra única de nuvem, sombra e pixels do Sentinel-2, usada pelas zonas e pelo painel.

Retira somente pixels. São as mesmas contas do Zonas de Colheita 1.3.6.
O Landsat tem a máscara própria dele (Fmask), em gee_source._hls_prepared."""

SHADOW_NIR = 2000            # B8 (x10000) abaixo disso, perto de nuvem = sombra
CS_MIN = 0.60                # Cloud Score+ (cs_cdf) abaixo disso o pixel sai (documentação: 0,50 a 0,65)
NUVEM_NDVI, NUVEM_NDMI = 0.20, 0.40   # quase sem vegetação E muita água: não é lavoura (provável nuvem)


def ndvi_s2(img):
    return img.select(["B8", "B4"]).normalizedDifference(["B8", "B4"]).rename("NDVI")


def ndmi_s2(img):
    b8a = img.select("B8A").divide(10000)
    b11 = img.select("B11").divide(10000)
    return b8a.subtract(b11).divide(b8a.add(b11)).rename("NDMI")


def ruim_s2(ee, img, prob, cloud_prob_max, filtros):
    """Imagem 'pixel ruim' (verdadeiro = sai), já com a margem de 20 m.

    prob: banda 'probability' do s2cloudless. filtros: cs_min (0 desliga) e fisico (bool);
    ndvi e ndmi são os limites dos valores impossíveis (padrão NUVEM_NDVI e NUVEM_NDMI)."""
    scl = img.select("SCL")
    bad = (scl.eq(0).Or(scl.eq(1)).Or(scl.eq(3)).Or(scl.eq(8))
           .Or(scl.eq(9)).Or(scl.eq(10)).Or(scl.eq(11)))
    bad = bad.Or(prob.gt(cloud_prob_max))
    # sombra de nuvem: pixel escuro (NIR) dentro da projeção geométrica das nuvens na direção
    # oposta ao sol (até ~1 km). A classe SCL de sombra sozinha deixa passar muita sombra.
    cld = scl.eq(8).Or(scl.eq(9)).Or(scl.eq(10)).Or(prob.gt(cloud_prob_max))
    az = ee.Number(90).subtract(ee.Number(img.get("MEAN_SOLAR_AZIMUTH_ANGLE")))
    proj = (cld.directionalDistanceTransform(az, 10)
            .reproject(crs=img.select("B8").projection(), scale=100)
            .select("distance").mask())
    dark = img.select("B8").lt(SHADOW_NIR).And(scl.neq(6))        # SCL 6 = água, não é sombra
    bad = bad.Or(proj.And(dark))
    if filtros["cs_min"]:      # imagem sem nota do Cloud Score+: este filtro não atua nela
        bad = bad.Or(img.select("cs_cdf").unmask(1, False).lt(filtros["cs_min"]))
    if filtros["fisico"]:
        bad = bad.Or(ndvi_s2(img).lt(filtros.get("ndvi", NUVEM_NDVI))
                     .And(ndmi_s2(img).gt(filtros.get("ndmi", NUVEM_NDMI))))
    return bad.focalMax(radius=20, kernelType="circle", units="meters")
