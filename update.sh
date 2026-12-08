#!/usr/bin/env bash
# ==============================================================================
# ATC VISION — ATUALIZADOR RÁPIDO DE PRODUÇÃO (LXC / VPS)
# Preserva .env, volumes Docker (PostgreSQL e PDFs) e credenciais existentes.
# ==============================================================================

set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export LANG=C.UTF-8
export LC_ALL=C.UTF-8

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

FORCE_RESET=false
NO_CACHE=false
TARGET_BRANCH=""
INSTALL_DIR=""

usage() {
  cat << 'EOF'
Uso: sudo bash update.sh [opções]

Opções:
  --force-reset      Descarta alterações locais rastreadas e alinha com origin/<branch>
  --no-cache         Executa 'docker compose build --no-cache'
  --branch <nome>    Define explicitamente a branch a atualizar (padrão: branch atual ou main)
  --dir <caminho>    Diretório da instalação (padrão: diretório do script ou /opt/atc-vision)
  -h, --help         Exibe esta ajuda
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --force-reset)
      FORCE_RESET=true
      shift
      ;;
    --no-cache)
      NO_CACHE=true
      shift
      ;;
    --branch)
      TARGET_BRANCH="${2:-}"
      if [[ -z "${TARGET_BRANCH}" ]]; then
        echo -e "${RED}[ERRO] --branch requer um nome de branch.${NC}"
        exit 1
      fi
      shift 2
      ;;
    --dir)
      INSTALL_DIR="${2:-}"
      if [[ -z "${INSTALL_DIR}" ]]; then
        echo -e "${RED}[ERRO] --dir requer um caminho.${NC}"
        exit 1
      fi
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo -e "${RED}[ERRO] Opção desconhecida: $1${NC}"
      usage
      exit 1
      ;;
  esac
done

if [[ "${EUID}" -ne 0 ]]; then
  echo -e "${RED}[ERRO] Este atualizador requer privilégios de superusuário (root).${NC}"
  echo -e "Execute: ${BOLD}sudo bash $0${NC}"
  exit 1
fi

for cmd in docker git curl; do
  if ! command -v "${cmd}" &>/dev/null; then
    echo -e "${RED}[ERRO] Comando obrigatório não encontrado: ${cmd}${NC}"
    exit 1
  fi
done

if ! docker compose version &>/dev/null; then
  echo -e "${RED}[ERRO] Plugin 'docker compose' não está disponível.${NC}"
  exit 1
fi

if [[ -z "${INSTALL_DIR}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if [[ -f "${SCRIPT_DIR}/docker-compose.yml" ]]; then
    INSTALL_DIR="${SCRIPT_DIR}"
  elif [[ -f "./docker-compose.yml" ]]; then
    INSTALL_DIR="$(pwd)"
  else
    INSTALL_DIR="/opt/atc-vision"
  fi
fi

if [[ ! -f "${INSTALL_DIR}/docker-compose.yml" || ! -f "${INSTALL_DIR}/.env" ]]; then
  echo -e "${RED}[ERRO] Instalação não encontrada em ${INSTALL_DIR} (.env e docker-compose.yml obrigatórios).${NC}"
  echo -e "Use ${BOLD}sudo bash install.sh${NC} para instalação inicial."
  exit 1
fi

cd "${INSTALL_DIR}"
chmod 600 "${INSTALL_DIR}/.env"

read_env_val() {
  local key="$1"
  local file="$2"
  grep -E "^${key}=" "${file}" 2>/dev/null | head -n1 | cut -d'=' -f2- | tr -d '\r\n' || true
}

HOST_PORT=$(read_env_val "HOST_PORT" "${INSTALL_DIR}/.env")
HOST_PORT="${HOST_PORT:-8085}"
PG_DB=$(read_env_val "POSTGRES_DB" "${INSTALL_DIR}/.env")
PG_DB="${PG_DB:-atc_vision}"
PG_USER=$(read_env_val "POSTGRES_USER" "${INSTALL_DIR}/.env")
PG_USER="${PG_USER:-atc_user}"

echo -e "${CYAN}==============================================================================${NC}"
echo -e "${BOLD}ATC VISION — Atualização Rápida em ${INSTALL_DIR}${NC}"
echo -e "${CYAN}==============================================================================${NC}"

# 1. Atualizar código via Git (preservando .env)
if [[ -d "${INSTALL_DIR}/.git" ]]; then
  echo -e "${BLUE}[1/5] Atualizando repositório Git...${NC}"
  if [[ -z "${TARGET_BRANCH}" ]]; then
    TARGET_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "main")
    if [[ -z "${TARGET_BRANCH}" || "${TARGET_BRANCH}" == "HEAD" ]]; then
      TARGET_BRANCH="main"
    fi
  fi

  if [[ "${FORCE_RESET}" == "true" ]]; then
    echo -e "${YELLOW}[AVISO] --force-reset ativo: alinhando com origin/${TARGET_BRANCH}...${NC}"
    git fetch origin "${TARGET_BRANCH}"
    git checkout -f "${TARGET_BRANCH}"
    git reset --hard "origin/${TARGET_BRANCH}"
  else
    DIRTY_FILES=$(git status --porcelain --untracked-files=no)
    if [[ -n "${DIRTY_FILES}" ]]; then
      echo -e "${RED}[ERRO] Existem alterações locais rastreadas em ${INSTALL_DIR}:${NC}"
      echo "${DIRTY_FILES}"
      echo -e "Faça commit/stash ou execute: ${BOLD}sudo bash update.sh --force-reset${NC}"
      exit 1
    fi
    git fetch origin "${TARGET_BRANCH}"
    git pull --ff-only origin "${TARGET_BRANCH}"
  fi
  echo -e "${GREEN}[OK] Código atualizado na branch '${TARGET_BRANCH}'.${NC}"
else
  echo -e "${YELLOW}[1/5] Diretório sem repositório .git — pulando git pull.${NC}"
fi

# 2. Compilar imagens antes de recriar containers (evita downtime durante build)
echo -e "${BLUE}[2/5] Compilando imagens Docker...${NC}"
export BUILD_COMMIT="$(git -C "${INSTALL_DIR}" rev-parse --short HEAD 2>/dev/null || echo 'local')"
export BUILD_DATE="$(TZ=America/Sao_Paulo date '+%Y-%m-%d %H:%M BRT' 2>/dev/null || date -u '+%Y-%m-%dT%H:%M:%SZ')"
export VITE_APP_VERSION="1.1.0"
echo -e "${BLUE}[INFO] Versão v${VITE_APP_VERSION} | Commit: ${BUILD_COMMIT} | Build: ${BUILD_DATE}${NC}"

BUILD_ARGS=()
if [[ "${NO_CACHE}" == "true" ]]; then
  BUILD_ARGS+=("--no-cache")
fi
docker compose build "${BUILD_ARGS[@]}"

# 3. Subir novos containers preservando volumes e .env
echo -e "${BLUE}[3/5] Recriando e iniciando containers...${NC}"
if ! docker compose up -d --remove-orphans; then
  echo -e "${RED}[ERRO CRÍTICO] Falha ao subir containers.${NC}"
  docker compose logs backend --tail 50 || true
  exit 1
fi

# 4. Aguardar DB + Backend health e aplicar migrações Alembic estritamente
echo -ne "${BLUE}[4/5] Aguardando PostgreSQL (${PG_DB})..."
DB_READY=false
for i in {1..45}; do
  if docker compose exec -T db pg_isready -U "${PG_USER}" -d "${PG_DB}" > /dev/null 2>&1; then
    echo -e " ${GREEN}[OK]${NC}"
    DB_READY=true
    break
  fi
  echo -ne "."
  sleep 1
done
if [[ "${DB_READY}" != "true" ]]; then
  echo -e "\n${RED}[ERRO CRÍTICO] PostgreSQL não respondeu no tempo esperado.${NC}"
  docker compose logs db --tail 30 || true
  exit 1
fi

echo -ne "${BLUE}[4/5] Aguardando saúde do backend..."
BACKEND_READY=false
for i in {1..45}; do
  if docker compose exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')" > /dev/null 2>&1; then
    echo -e " ${GREEN}[OK]${NC}"
    BACKEND_READY=true
    break
  fi
  echo -ne "."
  sleep 1
done
if [[ "${BACKEND_READY}" != "true" ]]; then
  echo -e "\n${RED}[ERRO CRÍTICO] Backend não respondeu ao healthcheck.${NC}"
  docker compose logs backend --tail 50 || true
  exit 1
fi

echo -e "${BLUE}[4/5] Executando migrações Alembic...${NC}"
CURRENT_REV=$(docker compose exec -T backend alembic current 2>&1 || true)
set +e
ALEMBIC_OUTPUT=$(docker compose exec -T backend alembic upgrade head 2>&1)
ALEMBIC_EXIT=$?
set -e
if [[ "${ALEMBIC_EXIT}" -ne 0 ]]; then
  if [[ ! "${CURRENT_REV}" =~ [0-9a-f]{6,} ]] && echo "${ALEMBIC_OUTPUT}" | grep -qi "already exists"; then
    echo -e "${YELLOW}[INFO] Schema inicial sem revisão registrada. Sincronizando com stamp head...${NC}"
    docker compose exec -T backend alembic stamp head
    docker compose exec -T backend alembic upgrade head
  else
    echo -e "${RED}[ERRO CRÍTICO] Falha nas migrações Alembic (exit ${ALEMBIC_EXIT}):${NC}"
    echo "${ALEMBIC_OUTPUT}"
    docker compose logs backend --tail 50 || true
    exit 1
  fi
fi
echo -e "${GREEN}[OK] Migrações aplicadas com sucesso.${NC}"

# 5. Verificação HTTP final e status dos containers
echo -ne "${BLUE}[5/5] Verificando resposta HTTP em http://127.0.0.1:${HOST_PORT}...${NC}"
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${HOST_PORT}" || echo "000")
if [[ "${HTTP_CODE}" == "200" || "${HTTP_CODE}" == "304" ]]; then
  echo -e " ${GREEN}[HTTP ${HTTP_CODE} OK]${NC}"
else
  echo -e " ${RED}[FALHA: HTTP ${HTTP_CODE}]${NC}"
  docker compose logs frontend --tail 30 || true
  docker compose logs backend --tail 30 || true
  exit 1
fi

echo ""
echo -e "${BOLD}Status atual dos containers:${NC}"
docker compose ps
echo ""
echo -e "${GREEN}[OK] Atualização do ATC Vision concluída com sucesso!${NC}"
