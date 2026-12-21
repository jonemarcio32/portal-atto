// Exemplo de configuração de runtime (NÃO coloque e-mails ou chaves reais no repositório).
// Em produção, o workflow .github/workflows/deploy.yml gera web/config.runtime.js
// automaticamente a partir dos GitHub Secrets.
window.ATTO_CONFIG = {
  googleClientId: "",
  allowedEmails: [
    // "usuario1@attosementes.com.br",
    // "usuario2@attosementes.com.br",
    // "usuario3@attosementes.com.br",
    // "usuario4@attosementes.com.br"
  ],
  appTitle: "Portal ATTO — Agricultura Digital",
  environment: "local"
};
