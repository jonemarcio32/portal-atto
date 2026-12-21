# Portal ATTO — Agricultura Digital

Portal web responsivo (*mobile-first*) da **ATTO Sementes**, publicado via **GitHub Pages + GitHub Actions**, reunindo os cálculos reaproveitados dos plugins QGIS:

- **Painel de Variabilidade (`v0.28.6`)**: módulos originais intactos em `calculos/painel_variabilidade/`.
- **RUSLE Conservacionista (`v1.0.16`)**: módulos originais de cálculo intactos em `calculos/rusle_conservacionista/`.

> **Segurança:** o `.gitignore` bloqueia dados reais (`*.geojson`, `*.xlsx`, `*.zip`, `*.tif`, `*.gpkg`, `saida_variabilidade/`) e credenciais (`web/config.runtime.js`, `.env`, chaves). Nunca envie chaves, senhas ou listas de e-mails para o repositório.

---

## Como usar

### 1. Executar os testes automatizados
```powershell
python -m unittest discover -s tests -v
python -m pytest -q calculos/painel_variabilidade/tests/
```

### 2. Gerar os dados do Painel de Variabilidade
```powershell
python scripts/gerar_dados_variabilidade.py `
  --planilha Datas_plantio.xlsx `
  --geojson "MAPA GERAL 2027.geojson" `
  --corte 2026-12-21 `
  --saida saida_variabilidade/variabilidade_portal.json
```
Se quiser incluir os polígonos no mesmo arquivo para exibir direto no mapa: adicione `--incluir-geometria`.  
Depois, abra o Portal ATTO e clique em **Carregar dados (JSON)** na aba **Variabilidade**.

### 3. Consultar resultados do RUSLE (modo híbrido)
Na aba **RUSLE**:
- Clique em **Carregar relatório JSON** para subir `relatorio_simulacao.json` gerado no QGIS.
- Clique em **Carregar mapas PNG** para visualizar os mapas técnicos (250 DPI).
- Na aba **Mapa GPS**, carregue camadas `.geojson` exportadas do QGIS e ative o **GPS** do navegador.
- Quando não houver MDT próprio, use a seção **Consulta de elevação SRTM** (via API pública Open-Meteo Elevation).

---

## Publicação no GitHub (repositório privado + GitHub Pages)

1. Crie um repositório **privado** no GitHub e envie os arquivos (dados reais e credenciais já são ignorados pelo `.gitignore`).
2. Em **Settings → Secrets and variables → Actions**, cadastre:
   - `GOOGLE_CLIENT_ID`: Client ID OAuth 2.0 Web criado no Google Cloud Console (com a URL do GitHub Pages em *Authorized JavaScript origins*).
   - `ALLOWED_EMAILS`: os 4 e-mails autorizados separados por vírgula.
   - *(Opcional — GEE na conta do Márcio)*: `GEE_PROJECT` e `GEE_SERVICE_ACCOUNT_JSON` (ou `GEE_REFRESH_TOKEN`).
3. Em **Settings → Pages**, defina **Source: GitHub Actions**.
4. A cada push em `main`, o workflow `.github/workflows/deploy.yml`:
   - roda todos os testes automatizados;
   - gera `web/config.runtime.js` a partir dos GitHub Secrets;
   - publica `web/` no GitHub Pages.
