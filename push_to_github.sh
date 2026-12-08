#!/usr/bin/env bash
# ==============================================================================
# ATC VISION — SCRIPT SEGURO DE ENVIO (PUSH) PARA O GITHUB (LINUX/BASH)
# Protege o .env e NÃO grava o token no arquivo .git/config ou linha de comando.
# ==============================================================================

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

COMMIT_MSG="${1:-feat: implantacao e atualizacao do sistema ATC Vision Full-Stack}"
FORCE_PUSH="${2:-false}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
ASKPASS_SCRIPT=""

cleanup() {
  if [[ -n "${ASKPASS_SCRIPT}" && -f "${ASKPASS_SCRIPT}" ]]; then
    rm -f "${ASKPASS_SCRIPT}"
  fi
  unset ATC_GIT_USERNAME ATC_GIT_TOKEN GIT_ASKPASS GIT_TERMINAL_PROMPT GCM_INTERACTIVE TOKEN 2>/dev/null || true
}
trap cleanup EXIT

cd "${SCRIPT_DIR}"

echo -e "${CYAN}==============================================================================${NC}"
echo -e "${BOLD}${CYAN}       ATC VISION — ENVIO SEGURO PARA O REPOSITÓRIO GITHUB                   ${NC}"
echo -e "${CYAN}==============================================================================${NC}"
echo ""

# 1. Verificar se o .env existe
if [[ ! -f "${ENV_FILE}" ]]; then
  echo -e "${RED}[ERRO CRÍTICO] Arquivo .env não encontrado em ${ENV_FILE}!${NC}"
  echo -e "${YELLOW}Crie o arquivo .env a partir de .env.example e preencha suas variáveis.${NC}"
  exit 1
fi

# 2. Ler credenciais do .env com segurança (suporta CRLF e BOM UTF-8)
REPO_URL=""
USERNAME=""
TOKEN=""
BRANCH="main"

while IFS= read -r raw_line || [[ -n "${raw_line}" ]]; do
  line="${raw_line%$'\r'}"
  line="${line#$'\xEF\xBB\xBF'}"
  [[ "${line}" =~ ^[[:space:]]*(#|$) ]] && continue
  [[ "${line}" != *"="* ]] && continue

  key="${line%%=*}"
  val="${line#*=}"

  clean_key=$(printf '%s' "${key}" | sed -E 's/^[[:space:]]*(export[[:space:]]+)?//; s/[[:space:]]*$//')
  clean_val=$(printf '%s' "${val}" | sed -E 's/^[[:space:]]*//; s/[[:space:]]*$//')
  if [[ "${clean_val}" =~ ^\"(.*)\"$ ]]; then
    clean_val="${BASH_REMATCH[1]}"
  elif [[ "${clean_val}" =~ ^\'(.*)\'$ ]]; then
    clean_val="${BASH_REMATCH[1]}"
  fi

  case "${clean_key}" in
    GITHUB_REPO_URL) REPO_URL="${clean_val}" ;;
    GITHUB_USERNAME) USERNAME="${clean_val}" ;;
    GITHUB_TOKEN)    TOKEN="${clean_val}" ;;
    GITHUB_BRANCH)   [[ -n "${clean_val}" ]] && BRANCH="${clean_val}" ;;
  esac
done < "${ENV_FILE}"

# 3. Validação dos campos e identidade Git
if [[ -z "${REPO_URL}" || "${REPO_URL}" == *"SEU_USUARIO"* || ! "${REPO_URL}" =~ ^https:// ]]; then
  echo -e "${RED}[ERRO] GITHUB_REPO_URL não configurado corretamente no .env!${NC}"
  echo -e "${YELLOW}Defina uma URL HTTPS válida (ex: https://github.com/usuario/ATC_Vision.git).${NC}"
  exit 1
fi

if [[ -z "${TOKEN}" || "${TOKEN}" == *"ghp_SEU_TOKEN"* ]]; then
  echo -e "${RED}[ERRO] GITHUB_TOKEN não configurado no .env!${NC}"
  echo -e "${YELLOW}Gere um Personal Access Token (PAT) no GitHub e cole no .env.${NC}"
  exit 1
fi

if [[ -z "${USERNAME}" || "${USERNAME}" == *"SEU_USUARIO"* ]]; then
  if [[ "${REPO_URL}" =~ github\.com/([^/]+)/ ]]; then
    USERNAME="${BASH_REMATCH[1]}"
  else
    USERNAME="git"
  fi
fi

GIT_USER_NAME="$(git config user.name 2>/dev/null || true)"
GIT_USER_EMAIL="$(git config user.email 2>/dev/null || true)"
if [[ -z "${GIT_USER_NAME}" || -z "${GIT_USER_EMAIL}" ]]; then
  echo -e "${RED}[ERRO] Identidade Git local (user.name / user.email) não configurada!${NC}"
  echo -e "${YELLOW}Configure antes de enviar:${NC}"
  echo -e "${YELLOW}  git config user.name \"Seu Nome\"${NC}"
  echo -e "${YELLOW}  git config user.email \"seu@email.com\"${NC}"
  exit 1
fi

# 4. Verificação de Segurança Anti-Vazamento
echo -e "${BLUE}[1/5] Executando auditoria de segurança anti-vazamento...${NC}"
if ! git check-ignore -q ".env" 2>/dev/null; then
  echo -e "${RED}[ERRO DE SEGURANÇA MÁXIMA] O arquivo .env NÃO está protegido pelo .gitignore!${NC}"
  echo -e "${RED}Abortando imediatamente para prevenir vazamento de credenciais na nuvem.${NC}"
  exit 1
fi
echo -e "  ${GREEN}✔ O arquivo .env está rigorosamente protegido pelo .gitignore.${NC}"

if [[ -n "$(git ls-files .env 2>/dev/null || true)" ]]; then
  echo -e "  ${YELLOW}⚠ .env foi rastreado anteriormente! Removendo do índice do Git...${NC}"
  git rm --cached --quiet .env
fi

# 5. Inicialização e verificação da branch local
echo -e "${BLUE}[2/5] Verificando repositório Git local...${NC}"
if [[ ! -d "${SCRIPT_DIR}/.git" ]]; then
  git init -b "${BRANCH}"
  echo -e "  ${GREEN}✔ Repositório Git inicializado na branch '${BRANCH}'.${NC}"
else
  if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
    git symbolic-ref HEAD "refs/heads/${BRANCH}"
    echo -e "  ${GREEN}✔ Branch inicial definida para '${BRANCH}'.${NC}"
  else
    CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
    if [[ "${CURRENT_BRANCH}" != "${BRANCH}" ]]; then
      echo -e "${RED}[ERRO] A branch atual é '${CURRENT_BRANCH}', diferente de GITHUB_BRANCH='${BRANCH}' no .env!${NC}"
      echo -e "${YELLOW}Troque de branch (git checkout ${BRANCH}) ou ajuste GITHUB_BRANCH no .env antes de continuar.${NC}"
      exit 1
    fi
    echo -e "  ${GREEN}✔ Branch ativa confirmada: '${BRANCH}'.${NC}"
  fi
fi

# 6. Configurar o Remote Origin com URL limpa
CLEAN_REPO_URL=$(printf '%s' "${REPO_URL}" | sed -E 's|https?://[^@]+@|https://|')
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "${CLEAN_REPO_URL}"
else
  git remote add origin "${CLEAN_REPO_URL}"
fi
echo -e "  ${GREEN}✔ Remoto 'origin' apontado para: ${CLEAN_REPO_URL}${NC}"
echo -e "  ${GREEN}✔ Credenciais NÃO foram salvas em .git/config.${NC}"

# 7. Adicionar arquivos
echo -e "${BLUE}[3/5] Indexando arquivos permitidos...${NC}"
git add -A

# 8. Verificação final de staged files (segura para espaços em nomes de arquivo)
LEAK_DETECTED=false
shopt -s nocasematch
while IFS= read -r -d '' staged; do
  [[ -z "${staged}" ]] && continue
  if [[ "${staged}" =~ (^|/)\.env(\.|$) && ! "${staged}" =~ (^|/)\.env\.example$ ]]; then
    echo -e "${RED}[ERRO CRÍTICO] Arquivo .env detectado no stage: ${staged}!${NC}"
    LEAK_DETECTED=true
  elif [[ "${staged}" =~ \.(key|pem|pfx|p12|token|pat|db|sqlite3?)$ ]]; then
    echo -e "${RED}[ERRO CRÍTICO] Arquivo de chave/token/banco detectado no stage: ${staged}!${NC}"
    LEAK_DETECTED=true
  elif [[ "${staged}" =~ (^|/)(credentials|client_secrets)\.json$ ]]; then
    echo -e "${RED}[ERRO CRÍTICO] Arquivo de credenciais JSON detectado no stage: ${staged}!${NC}"
    LEAK_DETECTED=true
  fi
done < <(git -c core.quotePath=false diff --name-only --cached -z)
shopt -u nocasematch

if [[ "${LEAK_DETECTED}" == "true" ]]; then
  echo -e "${RED}Cancelando envio. Remova ou ignore os arquivos sensíveis antes de continuar.${NC}"
  git reset --quiet
  exit 1
fi

# 9. Status e Commit (suporta HEAD não nascido)
echo -e "${BLUE}[4/5] Verificando alterações e criando commit...${NC}"
if [[ -z "$(git status --porcelain)" ]]; then
  echo -e "  ${YELLOW}ℹ Nenhuma alteração pendente para commit.${NC}"
else
  git status --short
  git commit -m "${COMMIT_MSG}"
  echo -e "  ${GREEN}✔ Commit realizado com sucesso.${NC}"
fi

# 10. Push usando GIT_ASKPASS temporário (sem token em args, disco ou .git/config)
echo -e "${BLUE}[5/5] Enviando para o GitHub (${BRANCH})...${NC}"
ASKPASS_SCRIPT="$(mktemp)"
chmod 700 "${ASKPASS_SCRIPT}"
cat > "${ASKPASS_SCRIPT}" <<'EOF'
#!/bin/sh
case "$1" in
  *[Uu]sername*) printf '%s\n' "${ATC_GIT_USERNAME}" ;;
  *[Pp]assword*) printf '%s\n' "${ATC_GIT_TOKEN}" ;;
  *) exit 1 ;;
esac
EOF

export ATC_GIT_USERNAME="${USERNAME}"
export ATC_GIT_TOKEN="${TOKEN}"
export GIT_ASKPASS="${ASKPASS_SCRIPT}"
export GIT_TERMINAL_PROMPT="0"
export GCM_INTERACTIVE="never"

set +e
if [[ "${FORCE_PUSH}" == "true" || "${FORCE_PUSH}" == "--force" ]]; then
  git -c credential.helper= push --force origin "${BRANCH}"
else
  git -c credential.helper= push -u origin "${BRANCH}"
fi
PUSH_EXIT=$?
set -e

if [[ ${PUSH_EXIT} -ne 0 ]]; then
  echo ""
  echo -e "${RED}[ERRO NO PUSH] O Git retornou código de erro ${PUSH_EXIT}.${NC}"
  echo -e "${YELLOW}Dica: se o repositório remoto contiver commits prévios, sincronize antes com:${NC}"
  echo -e "${YELLOW}  git pull --rebase origin ${BRANCH}${NC}"
  echo -e "${YELLOW}Somente se desejar sobrescrever o histórico remoto, use: ./push_to_github.sh \"msg\" --force${NC}"
  exit ${PUSH_EXIT}
fi

# Garantir que o upstream aponte apenas para 'origin'
git config "branch.${BRANCH}.remote" origin

echo ""
echo -e "${GREEN}==============================================================================${NC}"
echo -e "${BOLD}${GREEN}       ✔ PROJETO ENVIADO COM SUCESSO PARA O GITHUB!                           ${NC}"
echo -e "${GREEN}==============================================================================${NC}"
echo -e "Repositório: ${CYAN}${CLEAN_REPO_URL}${NC}"
echo -e "Branch:      ${CYAN}${BRANCH}${NC}"
echo -e "Segurança:   ${GREEN}Credenciais mantidas 100% seguras no arquivo local .env${NC}"
