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

### 2. Carregar os dados do Painel de Variabilidade (SQLite direto)
No portal, na aba **Variabilidade**, clique em **Carregar SQLite do painel** e selecione o arquivo `.sqlite` gerado no QGIS pelo plugin `Painel de Variabilidade` (ex.: `painel_variabilidade_25-26_21-12.sqlite`):

- **Computador:** selecione o arquivo direto da pasta da rodada (ex.: `RODADA_21-12-26`). A leitura roda em WebAssembly (`sql.js`) em modo somente leitura, sem enviar nada para servidor e sem gravar em `localStorage`.
- **Celular:** salve o `.sqlite` no Google Drive, OneDrive ou pasta **Downloads** do aparelho e escolha o arquivo pelo seletor do navegador. Para arquivos grandes (~150 MB), prefira fechar outras abas antes de abrir.
- **Opção secundária (JSON):** o botão **Carregar JSON (opcional)** continua disponível caso você prefira abrir um arquivo já convertido por `scripts/sqlite_para_portal.py` ou `scripts/gerar_dados_variabilidade.py`.

### 3. Testes e conferência do leitor SQLite (Node.js)
```powershell
npm install --no-save sql.js@1.12.0
node --test tests/test_sqlite_loader.mjs
node scripts/conferir_sqlite_vs_referencia.mjs
```

### 4. Consultar resultados do RUSLE (modo híbrido)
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
