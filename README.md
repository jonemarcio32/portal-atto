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

### 2. Painel de Variabilidade (o painel original do plugin, no navegador)
A aba **Variabilidade** mostra o **mesmo painel do plugin do QGIS** (abas Hoje, Análises, Homogeneidade, Ficha e Regras). Não há reescrita em JavaScript: o portal roda o **código Python original do plugin** (`calculos/painel_variabilidade`, sem alterações) dentro do navegador com [Pyodide](https://pyodide.org) (versão fixa 0.26.4), sobre o SQLite da análise, aberto em **somente leitura**.

- **Do computador/celular:** botão **Carregar SQLite do painel** e escolha o `.sqlite` da rodada (ex.: `painel_variabilidade_25-26_21-12.sqlite`). Nada é enviado a servidor nem guardado no navegador.
- **Do Drive (para os 4 usuários, sem pedir atualização):** com o secret `DRIVE_FOLDER_ID` configurado, aparece **Abrir análise mais recente (Drive)**. O portal lista a pasta, pega o `.sqlite` modificado por último e abre. Basta substituir o arquivo na pasta; quem tem acesso à pasta no Drive vê a análise nova. Usa o login Google do próprio usuário com permissão só de leitura (`drive.readonly`).
- **O que não funciona no portal:** botões que dependem de QGIS ou Earth Engine (nova análise, recalcular, importar chuva/clima, gerar/imprimir zonas, conferir imagem). Ficam esmaecidos e mostram um aviso.
- A primeira abertura baixa o Python do navegador (poucos segundos, depois fica em cache).

**Como a fidelidade é garantida:** `tests/test_painel.mjs` gera o painel no Pyodide e compara, caractere a caractere, com o gerado pelo Python normal (`scripts/gerar_painel_referencia.py`), além de abrir o painel num navegador simulado (jsdom) e conferir as 5 abas e a ausência de erros.

### 3. Testes do painel e do Drive (Node.js)
```powershell
npm install --no-save pyodide@0.26.4 jsdom
node --test tests/test_painel.mjs tests/test_drive.mjs
```
Para atualizar o plugin: troque a pasta `calculos/painel_variabilidade` pelos arquivos da nova versão (incluindo `ui/painel.html`) e rode os testes.

#### Configuração do Drive (uma vez)
1. No Google Cloud (mesmo projeto do Client ID): ativar a **Google Drive API** e, na tela de consentimento, incluir o escopo `.../auth/drive.readonly` (com 4 usuários de teste não precisa de verificação).
2. Compartilhar a pasta do Drive com os 4 e-mails (leitor). Copiar o ID da pasta (o trecho final da URL `.../folders/<ID>`).
3. No GitHub: *Settings → Secrets and variables → Actions → New secret* `DRIVE_FOLDER_ID` com esse ID; rodar o workflow de novo.

### 4. RUSLE Conservacionista no navegador
Na aba **RUSLE → Calcular no portal**:
1. Escolha o **MDT** (GeoTIFF) e o **GeoJSON** com os limites dos talhões (pode ser o mapa geral; o portal lista só os que caem dentro do MDT).
2. Marque os talhões, ajuste os 12 parâmetros se quiser (valores padrão do plugin) e clique em **Calcular RUSLE**.
3. Saem o relatório (cenários, zonas, cordões, talvegues), os 10 mapas técnicos, o **GeoPackage** para o QGIS e os rasters, num `.zip`.

Como funciona: o `processAlgorithm` **original** do plugin (v1.0.16) roda no Pyodide. O GDAL não existe no navegador, então `web/py/osgeo/` implementa só o que o plugin usa (numpy + shapely + pyproj + contourpy). Contra o GDAL real, num talhão de 282 ha: mesmo número de cordões e talvegues e relatório com diferença menor que 0,1%. Os arquivos não saem do aparelho. Use o computador: MDT grande consome memória (iPhone pode não aguentar).

Também dá para **carregar resultados prontos** do QGIS (`relatorio_simulacao.json` e PNGs), como antes.

### 5. Análise do Painel de Variabilidade guardada
O SQLite carregado (ou baixado do Drive) fica guardado no navegador (IndexedDB) com o painel já montado, e abre sozinho nas próximas visitas, até você carregar um mais novo. Carregar um arquivo mais antigo pede confirmação. O botão **Remover do aparelho** apaga. É por aparelho/navegador: para os 4 usuários verem o mesmo arquivo, use a pasta do Drive.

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
