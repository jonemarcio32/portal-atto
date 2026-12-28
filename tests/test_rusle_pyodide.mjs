// RUSLE no navegador: roda o código ORIGINAL do plugin (processAlgorithm) dentro do Pyodide, sobre um MDT sintético
// (nenhum dado real). Rodar: node --test tests/test_rusle_pyodide.mjs
// Precisa de `npm install --no-save pyodide@0.26.4`. PYODIDE_INDEX (opcional): Pyodide local, para rodar sem internet.
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const raiz = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const zip = path.join(os.tmpdir(), "plugin_rusle_teste.zip");
execFileSync("python3", ["-I", path.join(raiz, "scripts/empacotar_plugin.py"), "rusle", zip], { cwd: raiz });

const CODIGO = `
import sys, json
sys.path.insert(0, '/rusle')
import numpy as np
from osgeo import gdal
from pyproj import Transformer
import rusle_web

# MDT sintético: 240x240 px de 10 m (UTM 22S), encosta de ~6% com um vale no meio
n, res, x0, y0 = 240, 10.0, 200000.0, 8140000.0
xx, yy = np.meshgrid(np.arange(n), np.arange(n))
dem = 700 + 0.6 * yy + 0.004 * (xx - n / 2) ** 2
ds = gdal.GetDriverByName('GTiff').Create('/mdt.tif', n, n, 1, gdal.GDT_Float32)
ds.SetGeoTransform((x0, res, 0, y0, 0, -res))
from pyproj import CRS
ds.SetProjection(CRS.from_epsg(32722).to_wkt())
b = ds.GetRasterBand(1); b.SetNoDataValue(-9999.0); b.WriteArray(dem.astype('float32'))
gdal._gravar_pendentes('/mdt.tif')

# talhão de ~100 ha dentro do MDT, em lon/lat (como um KML do Google Earth)
ring_utm = [(x0 + 400, y0 - 400), (x0 + 1400, y0 - 400), (x0 + 1400, y0 - 1400), (x0 + 400, y0 - 1400), (x0 + 400, y0 - 400)]
t = Transformer.from_crs(32722, 4326, always_xy=True)
ring = [list(t.transform(x, y)) + [0.0] for x, y in ring_utm]
gj = {"type": "FeatureCollection", "features": [
  {"type": "Feature", "properties": {"TALHAO": "T1", "description": "Fazenda: TESTE | Talhão: T1"},
   "geometry": {"type": "Polygon", "coordinates": [ring]}},
  {"type": "Feature", "properties": {"TALHAO": "FORA"},
   "geometry": {"type": "Polygon", "coordinates": [[[-40, -10, 0], [-39.9, -10, 0], [-39.9, -9.9, 0], [-40, -10, 0]]]}}]}
open('/talhoes.geojson', 'w').write(json.dumps(gj))

lista = rusle_web.listar_talhoes('/mdt.tif', '/talhoes.geojson')
r = rusle_web.executar('/mdt.tif', '/talhoes.geojson', [0], {}, '/saida/r', lambda n_, m: None)
rel = json.load(open('/saida/r/relatorio_simulacao.json'))
json.dumps({'lista': lista, 'arquivos': r['arquivos'], 'rel': rel})
`;

test("RUSLE original roda no Pyodide e gera GPKG, mapas e relatório", { timeout: 600000 }, async () => {
  const { loadPyodide } = await import("pyodide");
  const py = await loadPyodide(process.env.PYODIDE_INDEX ? { indexURL: process.env.PYODIDE_INDEX } : {});
  await py.loadPackage(["numpy", "scipy", "shapely", "pyproj", "matplotlib", "pillow", "contourpy", "sqlite3"]);
  py.FS.mkdirTree("/rusle");
  const z = fs.readFileSync(zip);
  py.unpackArchive(new Uint8Array(z.buffer, z.byteOffset, z.length).slice(), "zip", { extractDir: "/rusle" });
  const saida = JSON.parse(py.runPython(CODIGO));

  assert.equal(saida.lista.talhoes.length, 1, "só o talhão dentro do MDT deve ser listado");
  assert.equal(saida.lista.talhoes[0].fazenda, "TESTE");
  assert.equal(saida.lista.talhoes[0].talhao, "T1");
  const pngs = saida.arquivos.filter((a) => a.endsWith(".png"));
  assert.equal(pngs.length, 10, "10 mapas técnicos");
  assert.ok(saida.arquivos.some((a) => a.endsWith(".gpkg")), "GeoPackage");
  assert.ok(saida.arquivos.includes("declividade_pct.tif") && saida.arquivos.includes("flow_accumulation_ha.tif"));
  const rel = saida.rel;
  assert.equal(rel.talhao, "T1");
  assert.ok(rel.area_poligono_ha > 90 && rel.area_poligono_ha < 110, "área ~100 ha: " + rel.area_poligono_ha);
  assert.ok(rel.cordoes.total > 0, "deve gerar cordões de contorno");
  assert.ok(rel.cenarios.MINIMO && rel.cenarios.COMPLETO, "cenários do RUSLE");
});
