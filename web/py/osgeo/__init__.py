"""Camada de compatibilidade `osgeo` (GDAL/OGR/OSR) para rodar o código ORIGINAL do plugin RUSLE
Conservacionista dentro do navegador (Pyodide), onde o GDAL não existe.
Implementa só o que o plugin usa, sobre numpy + shapely + pyproj + contourpy + scipy + sqlite3.
No computador (com GDAL real instalado) este pacote NÃO é usado."""
SHIM_PORTAL = True
