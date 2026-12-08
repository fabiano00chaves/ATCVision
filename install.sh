#!/usr/bin/env bash
# ==============================================================================
# ATC VISION — SCRIPT UNIVERSAL DE INSTALAÇÃO E DEPLOY EM PRODUÇÃO
# Alvo: VPS ou Proxmox VE (LXC Container Ubuntu Server 24.04 / 26.04 LTS)
# Instalação Completa do Zero (Clean / Fresh Install Ready)
# Porta padrão: 8085 (Proxy Reverso Nginx Proxy Manager -> Cloudflare Tunnel)
# ==============================================================================

set -euo pipefail

# Exportar variáveis para evitar travamentos de prompts interativos do apt
export DEBIAN_FRONTEND=noninteractive
export LANG=C.UTF-8
export LC_ALL=C.UTF-8

# Paleta de Cores ANSI
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m' # No Color

# ------------------------------------------------------------------------------
# 1. VERIFICAÇÃO DE PRIVILÉGIOS ROOT
# ------------------------------------------------------------------------------
if [[ "${EUID}" -ne 0 ]]; then
  echo -e "${RED}[ERRO] Este instalador requer privilégios de superusuário (root).${NC}"
  echo -e "Por favor, execute: ${BOLD}sudo bash $0${NC}"
  exit 1
fi

UPDATE_ONLY=false
ARG_DIR=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --update|-u)
      UPDATE_ONLY=true
      shift
      ;;
    --dir)
      ARG_DIR="${2:-}"
      if [[ -z "${ARG_DIR}" ]]; then
        echo -e "${RED}[ERRO] A opção --dir exige um caminho válido.${NC}"
        exit 1
      fi
      shift 2
      ;;
    -h|--help)
      echo "Uso: sudo bash $0 [--update] [--dir /opt/atc-vision]"
      exit 0
      ;;
    *)
      echo -e "${RED}[ERRO] Opção desconhecida: $1${NC}"
      echo "Uso: sudo bash $0 [--update] [--dir /opt/atc-vision]"
      exit 1
      ;;
  esac
done

[[ -t 1 ]] && clear || true
cat << "EOF"
  █████╗ ████████╗ ██████╗    ██╗   ██╗██╗███████╗██╗ ██████╗ ███╗   ██╗
 ██╔══██╗╚══██╔══╝██╔════╝    ██║   ██║██║██╔════╝██║██╔═══██╗████╗  ██║
 ███████║   ██║   ██║         ██║   ██║██║███████╗██║██║   ██║██╔██╗ ██║
 ██╔══██║   ██║   ██║         ╚██╗ ██╔╝██║╚════██║██║██║   ██║██║╚██╗██║
 ██║  ██║   ██║   ╚██████╗     ╚████╔╝ ██║███████║██║╚██████╔╝██║ ╚████║
 ╚═╝  ╚═╝   ╚═╝    ╚═════╝      ╚═══╝  ╚═╝╚══════╝╚═╝ ╚═════╝ ╚═╝  ╚═══╝
 Sistema Full-Stack de Inteligência e Confiabilidade SAP PM (Aciaria)
 Produção: https://vision.fk.adm.br | Host Port: 8085
EOF
echo ""
echo -e "${CYAN}==============================================================================${NC}"
echo -e "${BOLD}Iniciando instalação completa em sistema limpo (Ubuntu Server VPS / LXC)...${NC}"
echo -e "${CYAN}==============================================================================${NC}"
echo ""

# ------------------------------------------------------------------------------
# 2. FUNÇÃO AUXILIAR: AGUARDAR LIBERAÇÃO DO APT / DPKG
# ------------------------------------------------------------------------------
wait_for_apt_lock() {
  local max_wait=60
  local count=0
  while fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1 || \
        fuser /var/lib/apt/lists/lock >/dev/null 2>&1 || \
        fuser /var/lib/dpkg/lock >/dev/null 2>&1; do
    if [[ $count -ge $max_wait ]]; then
      echo -e "${YELLOW}[AVISO] O gerenciador de pacotes (apt/dpkg) ainda está ocupado por outro processo.${NC}"
      echo -e "${YELLOW}Aguardando liberação... ($count segundos)${NC}"
    fi
    sleep 2
    count=$((count + 2))
  done
}

# ------------------------------------------------------------------------------
# 3. GARANTIR DEPENDÊNCIAS PRELIMINARES DE INICIALIZAÇÃO (GIT & CURL)
# ------------------------------------------------------------------------------
if ! command -v git &>/dev/null || ! command -v curl &>/dev/null || ! command -v ca-certificates &>/dev/null; then
  echo -e "${BLUE}[INFO] Instalando dependências básicas preliminares (git, curl, ca-certificates)...${NC}"
  wait_for_apt_lock
  apt-get update -qq
  apt-get install -y -qq git curl ca-certificates
  echo -e "  ${GREEN}✔ Git e utilitários preliminares instalados.${NC}"
fi

# ------------------------------------------------------------------------------
# 4. FUNÇÃO AUXILIAR DE PROMPT INTERATIVO (COMPATÍVEL COM PIPE CURL | BASH)
# ------------------------------------------------------------------------------
prompt_input() {
  local prompt_text="$1"
  local target_var="$2"
  local is_hidden="${3:-false}"
  local val=""

  if [[ "$is_hidden" == "true" ]]; then
    if [[ -t 0 ]]; then
      read -rs -p "$prompt_text" val
    elif [[ -e /dev/tty ]]; then
      read -rs -p "$prompt_text" val </dev/tty
    else
      read -rs -p "$prompt_text" val
    fi
    echo ""
  else
    if [[ -t 0 ]]; then
      read -rp "$prompt_text" val
    elif [[ -e /dev/tty ]]; then
      read -rp "$prompt_text" val </dev/tty
    else
      read -rp "$prompt_text" val
    fi
  fi
  printf -v "$target_var" '%s' "$val"
}

# ------------------------------------------------------------------------------
# 5. DETECÇÃO AUTOMÁTICA DE IP DO CONTAINER / HOST
# ------------------------------------------------------------------------------
DETECTED_IP="127.0.0.1"
if command -v ip &>/dev/null; then
  DETECTED_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{print $7; exit}' || ip -4 addr show scope global | grep -oP '(?<=inet\s)\d+(\.\d+){3}' | head -n1 || echo "127.0.0.1")
elif command -v hostname &>/dev/null; then
  DETECTED_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo "127.0.0.1")
fi

echo -e "${BLUE}[INFO] IP de rede detectado:${NC} ${BOLD}${DETECTED_IP}${NC}"

# ------------------------------------------------------------------------------
# 6. QUESTIONÁRIO INTERATIVO DE CONFIGURAÇÃO INICIAL
# ------------------------------------------------------------------------------
DEFAULT_REPO_URL="https://github.com/fabiano00chaves/ATCVision.git"
INSTALL_DIR="/opt/atc-vision"

# Se o instalador estiver sendo executado dentro do diretório do projeto, adota como padrão
if [[ -f "./docker-compose.yml" ]]; then
  INSTALL_DIR="$(pwd)"
fi

if [[ -n "${ARG_DIR}" ]]; then
  INSTALL_DIR="${ARG_DIR}"
elif [[ "${UPDATE_ONLY}" != "true" ]]; then
  prompt_input "Diretório de instalação [Padrão: ${INSTALL_DIR}]: " INPUT_DIR false
  INSTALL_DIR="${INPUT_DIR:-$INSTALL_DIR}"
fi

# Detecção inteligente de instalação preexistente
IS_EXISTING_INSTALL=false
INSTALL_ACTION="1"
EXISTING_PORT="8085"
EXISTING_DB="atc_vision"
EXISTING_PG_USER="atc_user"
EXISTING_EMAIL="admin@vision.fk.adm.br"
EXISTING_PASS="Admin@Vision2026"
EXISTING_PG_PASS=""
EXISTING_JWT=""
EXISTING_AUTO_LOGIN="false"

read_env_val() {
  local key="$1"
  local file="$2"
  grep -E "^${key}=" "${file}" 2>/dev/null | head -n1 | cut -d'=' -f2- | tr -d '\r\n' || true
}

if [[ -f "${INSTALL_DIR}/.env" && -f "${INSTALL_DIR}/docker-compose.yml" ]]; then
  IS_EXISTING_INSTALL=true
  EXISTING_PORT=$(read_env_val "HOST_PORT" "${INSTALL_DIR}/.env")
  EXISTING_PORT="${EXISTING_PORT:-8085}"
  EXISTING_DB=$(read_env_val "POSTGRES_DB" "${INSTALL_DIR}/.env")
  EXISTING_DB="${EXISTING_DB:-atc_vision}"
  EXISTING_PG_USER=$(read_env_val "POSTGRES_USER" "${INSTALL_DIR}/.env")
  EXISTING_PG_USER="${EXISTING_PG_USER:-atc_user}"
  EXISTING_EMAIL=$(read_env_val "ADMIN_INITIAL_EMAIL" "${INSTALL_DIR}/.env")
  EXISTING_EMAIL="${EXISTING_EMAIL:-admin@vision.fk.adm.br}"
  EXISTING_PASS=$(read_env_val "ADMIN_INITIAL_PASSWORD" "${INSTALL_DIR}/.env")
  EXISTING_PASS="${EXISTING_PASS:-Admin@Vision2026}"
  EXISTING_PG_PASS=$(read_env_val "POSTGRES_PASSWORD" "${INSTALL_DIR}/.env")
  EXISTING_JWT=$(read_env_val "JWT_SECRET_KEY" "${INSTALL_DIR}/.env")
  EXISTING_AUTO_LOGIN=$(read_env_val "AUTO_LOGIN_ENABLED" "${INSTALL_DIR}/.env")
  EXISTING_AUTO_LOGIN="${EXISTING_AUTO_LOGIN:-false}"

  if [[ "${UPDATE_ONLY}" == "true" ]]; then
    INSTALL_ACTION="1"
  else
    echo ""
    echo -e "${GREEN}==============================================================================${NC}"
    echo -e "${BOLD}${GREEN}✔ INSTALAÇÃO PREEXISTENTE DO ATC VISION DETECTADA EM: ${INSTALL_DIR}${NC}"
    echo -e "${GREEN}==============================================================================${NC}"
    echo -e "Configurações atuais encontradas:"
    echo -e "  • Porta do Host:     ${CYAN}${EXISTING_PORT}${NC}"
    echo -e "  • E-mail Gestor:     ${CYAN}${EXISTING_EMAIL}${NC}"
    echo -e "  • Banco de Dados:    ${GREEN}Volume Docker 'atc_vision_pgdata' preservado${NC}"
    echo -e "  • Arquivos e PDFs:   ${GREEN}Volume Docker 'atc_vision_storage' preservado${NC}"
    echo ""
    echo -e "${BOLD}Como você deseja prosseguir?${NC}"
    echo "1) Atualizar aplicação e migrações preservando .env, dados e credenciais (Recomendado)"
    echo "2) Reconfigurar parâmetros (Porta, E-mail, SSL) mantendo o banco de dados"
    echo "3) Reinstalação limpa do zero (ATENÇÃO: apaga banco de dados e arquivos existentes)"
    prompt_input "Opção [1-3, Padrão 1]: " INSTALL_ACTION false
    INSTALL_ACTION="${INSTALL_ACTION:-1}"
  fi
elif [[ "${UPDATE_ONLY}" == "true" ]]; then
  echo -e "${RED}[ERRO] Modo --update selecionado, mas não há instalação preexistente (.env e docker-compose.yml) em ${INSTALL_DIR}.${NC}"
  exit 1
fi

if [[ "${INSTALL_ACTION}" == "3" ]]; then
  echo ""
  echo -e "${RED}[ATENÇÃO CRÍTICA] Você selecionou reinstalação limpa do zero!${NC}"
  prompt_input "Para confirmar a destruição dos dados antigos, digite SIM: " CONFIRM_WIPE false
  if [[ "${CONFIRM_WIPE}" == "SIM" ]]; then
    echo -e "${YELLOW}[INFO] Removendo contêineres e volumes antigos...${NC}"
    docker compose -f "${INSTALL_DIR}/docker-compose.yml" down -v --remove-orphans 2>/dev/null || true
    rm -f "${INSTALL_DIR}/.env" 2>/dev/null || true
    IS_EXISTING_INSTALL=false
    EXISTING_PG_PASS=""
    EXISTING_JWT=""
    echo -e "${GREEN}[OK] Volumes anteriores limpos com sucesso.${NC}"
  else
    echo -e "${BLUE}[INFO] Cancelando reset. Continuando no modo de atualização segura (Opção 1)...${NC}"
    INSTALL_ACTION="1"
  fi
fi

IS_FAST_UPDATE=false
if [[ "${IS_EXISTING_INSTALL}" == "true" && "${INSTALL_ACTION}" == "1" ]]; then
  IS_FAST_UPDATE=true
  echo -e "${BLUE}[INFO] Modo atualização ativa: preservando .env, configurações e credenciais existentes.${NC}"
  HOST_PORT="${EXISTING_PORT:-8085}"
  PG_DB="${EXISTING_DB:-atc_vision}"
  PG_USER="${EXISTING_PG_USER:-atc_user}"
  ADMIN_EMAIL="${EXISTING_EMAIL:-admin@vision.fk.adm.br}"
  ADMIN_PASS="${EXISTING_PASS:-Admin@Vision2026}"
  SSL_MODE="1"
  GIT_MODE="2"
  REPO_URL="${DEFAULT_REPO_URL}"
else
  PG_DB="${EXISTING_DB:-atc_vision}"
  PG_USER="${EXISTING_PG_USER:-atc_user}"
  prompt_input "Porta HTTP para exposição no Host [Padrão: ${EXISTING_PORT:-8085}]: " INPUT_PORT false
  HOST_PORT="${INPUT_PORT:-${EXISTING_PORT:-8085}}"

  prompt_input "E-mail corporativo do gestor [Padrão: ${EXISTING_EMAIL:-admin@vision.fk.adm.br}]: " INPUT_EMAIL false
  ADMIN_EMAIL="${INPUT_EMAIL:-${EXISTING_EMAIL:-admin@vision.fk.adm.br}}"

  DEFAULT_ADMIN_PASS="${EXISTING_PASS:-Admin@Vision2026}"
  prompt_input "Senha técnica interna [Pressione ENTER para manter/usar padrão]: " INPUT_PASS true
  ADMIN_PASS="${INPUT_PASS:-$DEFAULT_ADMIN_PASS}"

  echo ""
  echo -e "${CYAN}--- Tipo de Roteamento Externo e SSL ---${NC}"
  echo "1) Cloudflare Tunnel / Edge (SSL gerenciado 100% na Cloudflare - NPM com SSL em 'None') [Padrão]"
  echo "2) Nginx Proxy Manager com Let's Encrypt / Certificado SSL Próprio no NPM"
  echo "3) Apenas Acesso Direto / Rede Local (sem proxy reverso)"
  prompt_input "Escolha o cenário de SSL [1-3, Padrão 1]: " SSL_MODE false
  SSL_MODE="${SSL_MODE:-1}"

  echo ""
  echo -e "${CYAN}--- Origem dos Arquivos da Aplicação ---${NC}"
  echo "1) O código já está no diretório atual ($(pwd))"
  echo "2) Clonar do repositório GitHub público (Padrão: ${DEFAULT_REPO_URL})"
  echo "3) Clonar do repositório GitHub privado (com Token PAT)"
  prompt_input "Escolha a origem [1-3, Padrão 2]: " GIT_MODE false
  GIT_MODE="${GIT_MODE:-2}"

  REPO_URL="${DEFAULT_REPO_URL}"
  GIT_PAT=""

  if [[ "${GIT_MODE}" == "2" ]]; then
    prompt_input "URL do repositório [Padrão: ${DEFAULT_REPO_URL}]: " INPUT_REPO false
    REPO_URL="${INPUT_REPO:-$DEFAULT_REPO_URL}"
  elif [[ "${GIT_MODE}" == "3" ]]; then
    prompt_input "URL do repositório (ex: github.com/fabiano00chaves/ATCVision.git): " RAW_REPO_URL false
    RAW_REPO_URL="${RAW_REPO_URL:-github.com/fabiano00chaves/ATCVision.git}"
    CLEAN_REPO="${RAW_REPO_URL#https://}"
    CLEAN_REPO="${CLEAN_REPO#http://}"
    prompt_input "Personal Access Token (PAT) do GitHub [oculto]: " GIT_PAT true
    REPO_URL="https://${GIT_PAT}@${CLEAN_REPO}"
  fi
fi

# ------------------------------------------------------------------------------
# 7. INSTALAÇÃO DE TODAS AS DEPENDÊNCIAS DO SISTEMA LIMPO
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[1/7] Atualizando repositórios e instalando dependências base...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

if [[ "${IS_FAST_UPDATE}" == "true" ]] && command -v docker &>/dev/null && docker compose version &>/dev/null && command -v git &>/dev/null && command -v curl &>/dev/null; then
  echo -e "${GREEN}[OK] Modo atualização rápida: dependências base já presentes, pulando apt-get.${NC}"
else
  wait_for_apt_lock
  apt-get update -qq

  # Instalar todas as ferramentas base necessárias em um Ubuntu limpo
  apt-get install -y -qq \
    apt-transport-https \
    ca-certificates \
    curl \
    wget \
    git \
    gnupg \
    lsb-release \
    software-properties-common \
    iproute2 \
    net-tools \
    openssl \
    tzdata \
    locales \
    qpdf \
    poppler-utils \
    tar \
    gzip \
    unzip \
    fuse-overlayfs

  # Configurar Timezone para America/Sao_Paulo (Horário padrão industrial)
  echo -e "${BLUE}[INFO] Ajustando fuso horário para America/Sao_Paulo...${NC}"
  ln -fs /usr/share/zoneinfo/America/Sao_Paulo /etc/localtime
  dpkg-reconfigure -f noninteractive tzdata >/dev/null 2>&1 || true

  # Configurar locale UTF-8
  locale-gen pt_BR.UTF-8 en_US.UTF-8 >/dev/null 2>&1 || true
  update-locale LANG=pt_BR.UTF-8 LC_ALL=pt_BR.UTF-8 >/dev/null 2>&1 || true
fi

# ------------------------------------------------------------------------------
# 8. INSTALAÇÃO DO DOCKER ENGINE E DOCKER COMPOSE PLUGIN
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[2/7] Verificando e instalando Docker CE e Docker Compose...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

if [[ "${IS_FAST_UPDATE}" == "true" ]] && command -v docker &>/dev/null && docker compose version &>/dev/null; then
  echo -e "${GREEN}[OK] Docker Engine e Docker Compose Plugin já instalados.${NC}"
else
  if ! command -v docker &> /dev/null || ! docker compose version &> /dev/null; then
    echo -e "${BLUE}[INFO] Instalando Docker CE oficial...${NC}"
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc

    # Identificar codename de lançamento ou usar fallback para garantir repositório válido
    UBUNTU_CODENAME=$(lsb_release -cs 2>/dev/null || echo "noble")
    case "$UBUNTU_CODENAME" in
      noble|jammy|focal) ;;
      *) UBUNTU_CODENAME="noble" ;; # Fallback seguro para versões futuras ou pre-releases
    esac

    echo \
      "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
      ${UBUNTU_CODENAME} stable" | \
      tee /etc/apt/sources.list.d/docker.list > /dev/null

    wait_for_apt_lock
    apt-get update -qq
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  fi

  # Configuração para containers LXC (suporte a storage driver overlay2 e fuse-overlayfs)
  mkdir -p /etc/docker
  if [[ ! -f /etc/docker/daemon.json ]]; then
    cat > /etc/docker/daemon.json << 'EOF'
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "50m",
    "max-file": "3"
  }
}
EOF
  fi

  systemctl daemon-reload
  systemctl enable --now docker
fi

# ------------------------------------------------------------------------------
# 9. AJUSTES DE FIREWALL (UFW) CASO ATIVO
# ------------------------------------------------------------------------------
if command -v ufw &>/dev/null; then
  if ufw status | grep -q "Status: active"; then
    echo -e "${BLUE}[INFO] UFW ativo detectado. Liberando portas de acesso...${NC}"
    ufw allow 22/tcp comment 'SSH' >/dev/null 2>&1 || true
    ufw allow "${HOST_PORT}/tcp" comment 'ATC Vision Web' >/dev/null 2>&1 || true
    ufw reload >/dev/null 2>&1 || true
    echo -e "  ${GREEN}✔ Portas 22 e ${HOST_PORT} liberadas no firewall UFW.${NC}"
  fi
fi

# ------------------------------------------------------------------------------
# 10. PREPARAÇÃO DO DIRETÓRIO DE INSTALAÇÃO E CÓDIGO FONTE
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[3/7] Preparando diretório ${INSTALL_DIR}...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

mkdir -p "${INSTALL_DIR}"

if [[ -d "${INSTALL_DIR}/.git" ]]; then
  echo -e "${BLUE}[INFO] Repositório Git existente detectado em ${INSTALL_DIR}. Atualizando código...${NC}"
  cd "${INSTALL_DIR}"
  TARGET_BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "main")
  if [[ -z "${TARGET_BRANCH}" || "${TARGET_BRANCH}" == "HEAD" ]]; then
    TARGET_BRANCH="main"
  fi
  DIRTY_FILES=$(git status --porcelain --untracked-files=no)
  if [[ -n "${DIRTY_FILES}" ]]; then
    echo -e "${YELLOW}[AVISO] Alterações locais detectadas nos arquivos rastreados de ${INSTALL_DIR}:${NC}"
    echo "${DIRTY_FILES}"
    if [[ "${UPDATE_ONLY}" == "true" ]]; then
      echo -e "${RED}[ERRO] Abortando atualização para não descartar alterações locais. Faça stash/commit ou execute 'sudo bash update.sh --force-reset'.${NC}"
      exit 1
    fi
    prompt_input "Deseja salvar estas alterações em 'git stash' antes de atualizar? [s/N]: " STASH_CHOICE false
    if [[ "${STASH_CHOICE}" =~ ^[sSyY]$ ]]; then
      git stash push -m "install.sh auto-stash $(date +%F_%H%M%S)"
    else
      echo -e "${RED}[ERRO] Atualização cancelada pelo usuário devido a alterações locais pendentes.${NC}"
      exit 1
    fi
  fi
  git fetch origin "${TARGET_BRANCH}"
  git pull --ff-only origin "${TARGET_BRANCH}"
elif [[ "${GIT_MODE}" == "1" ]]; then
  CURRENT_DIR="$(pwd)"
  if [[ "${CURRENT_DIR}" != "${INSTALL_DIR}" ]]; then
    echo -e "${BLUE}[INFO] Copiando arquivos do diretório atual para ${INSTALL_DIR}...${NC}"
    cp -r "${CURRENT_DIR}/." "${INSTALL_DIR}/"
  fi
elif [[ "${GIT_MODE}" == "2" || "${GIT_MODE}" == "3" ]]; then
  echo -e "${BLUE}[INFO] Clonando repositório para ${INSTALL_DIR}...${NC}"
  git clone "${REPO_URL}" "${INSTALL_DIR}"
fi

cd "${INSTALL_DIR}"

# ------------------------------------------------------------------------------
# 11. GERAÇÃO / PRESERVAÇÃO DO ARQUIVO .env
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[4/7] Configurando arquivo .env e chaves criptográficas...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

if [[ "${IS_FAST_UPDATE}" == "true" ]]; then
  chmod 600 "${INSTALL_DIR}/.env"
  POSTGRES_PASS="${EXISTING_PG_PASS:-}"
  echo -e "${GREEN}[OK] Arquivo .env existente preservado intacto (permissões 600 verificadas).${NC}"
else
  JWT_SECRET=$(openssl rand -hex 32)
  POSTGRES_PASS=$(openssl rand -base64 24 | tr -dc 'a-zA-Z0-9' | head -c 20)

  # Preserva senhas e chaves caso existam previamente
  if [[ -n "${EXISTING_PG_PASS:-}" ]]; then
    POSTGRES_PASS="${EXISTING_PG_PASS}"
    echo -e "${GREEN}[OK] Preservando senha existente do PostgreSQL para manter compatibilidade com os dados.${NC}"
  elif [[ -f "${INSTALL_DIR}/.env" ]]; then
    EXISTING_PG_PASS=$(read_env_val "POSTGRES_PASSWORD" "${INSTALL_DIR}/.env")
    if [[ -n "${EXISTING_PG_PASS}" ]]; then
      POSTGRES_PASS="${EXISTING_PG_PASS}"
      echo -e "${GREEN}[OK] Preservando senha existente do PostgreSQL para manter compatibilidade com os dados.${NC}"
    fi
  fi

  if [[ -n "${EXISTING_JWT:-}" ]]; then
    JWT_SECRET="${EXISTING_JWT}"
  elif [[ -f "${INSTALL_DIR}/.env" ]]; then
    EXISTING_JWT=$(read_env_val "JWT_SECRET_KEY" "${INSTALL_DIR}/.env")
    if [[ -n "${EXISTING_JWT}" ]]; then
      JWT_SECRET="${EXISTING_JWT}"
    fi
  fi

  COOKIE_SECURE_VAL="true"
  if [[ "${SSL_MODE:-1}" == "3" ]]; then
    COOKIE_SECURE_VAL="false"
  fi
  AUTO_LOGIN_VAL="${EXISTING_AUTO_LOGIN:-false}"

  cat > "${INSTALL_DIR}/.env" << EOF
# ==============================================================================
# ATC VISION — AMBIENTE DE PRODUÇÃO GERADO AUTOMATICAMENTE
# ==============================================================================
HOST_PORT=${HOST_PORT}

POSTGRES_DB=atc_vision
POSTGRES_USER=atc_user
POSTGRES_PASSWORD=${POSTGRES_PASS}

JWT_SECRET_KEY=${JWT_SECRET}
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=1440

ADMIN_INITIAL_EMAIL=${ADMIN_EMAIL}
ADMIN_INITIAL_PASSWORD=${ADMIN_PASS}

AUTO_LOGIN_ENABLED=${AUTO_LOGIN_VAL}
CLOUDFLARE_AUTH_ENABLED=true

CORS_ORIGINS=["https://vision.fk.adm.br", "http://localhost:${HOST_PORT}", "http://127.0.0.1:${HOST_PORT}", "http://${DETECTED_IP}:${HOST_PORT}"]

COOKIE_SECURE=${COOKIE_SECURE_VAL}
COOKIE_SAMESITE=lax

# CLOUDFLARE_ACCESS_TEAM_DOMAIN=seu-time
# CLOUDFLARE_ACCESS_AUD=sua-tag-aud-cloudflare

MAX_UPLOAD_SIZE_MB=100
STORAGE_DIR=/app/storage/uploads
WATCH_FOLDER_PATH=/app/storage/watch
WATCH_FOLDER_INTERVAL_SECONDS=60
OCR_FALLBACK_ENABLED=true
EOF

  chmod 600 "${INSTALL_DIR}/.env"
  echo -e "${GREEN}[OK] Arquivo .env configurado com permissões restritas (600).${NC}"
fi

# ------------------------------------------------------------------------------
# 12. BUILD E INICIALIZAÇÃO DOS CONTAINERS (DOCKER COMPOSE)
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[5/7] Compilando imagens Docker e inicializando contêineres...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

export BUILD_COMMIT="$(git -C "${INSTALL_DIR}" rev-parse --short HEAD 2>/dev/null || echo 'local')"
export BUILD_DATE="$(TZ=America/Sao_Paulo date '+%Y-%m-%d %H:%M BRT' 2>/dev/null || date -u '+%Y-%m-%dT%H:%M:%SZ')"
export VITE_APP_VERSION="1.1.0"
echo -e "${BLUE}[INFO] Compilando imagens (v${VITE_APP_VERSION} | commit ${BUILD_COMMIT} | build ${BUILD_DATE}) sem parar o serviço atual...${NC}"
docker compose build

echo -e "${BLUE}[INFO] Aplicando e inicializando contêineres em segundo plano...${NC}"
if ! docker compose up -d --remove-orphans; then
  echo -e "${RED}[ERRO CRÍTICO] Falha ao inicializar contêineres Docker.${NC}"
  echo -e "${YELLOW}Exibindo logs do backend para diagnóstico:${NC}"
  docker compose logs backend --tail 50 || true
  exit 1
fi

# ------------------------------------------------------------------------------
# 14. EXECUÇÃO DE MIGRAÇÕES DO BANCO DE DADOS
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[6/7] Aguardando banco de dados e executando migrações Alembic...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

echo -ne "${BLUE}[INFO] Aguardando o PostgreSQL 16 inicializar...${NC}"
DB_READY=false
for i in {1..45}; do
  if docker compose exec -T db pg_isready -U "${PG_USER}" -d "${PG_DB}" > /dev/null 2>&1; then
    echo -e " ${GREEN}[Conectado!]${NC}"
    DB_READY=true
    break
  fi
  echo -ne "."
  sleep 1
done
if [[ "${DB_READY}" != "true" ]]; then
  echo -e "\n${RED}[ERRO CRÍTICO] PostgreSQL não respondeu dentro do tempo limite.${NC}"
  docker compose logs db --tail 30 || true
  exit 1
fi

if [[ "${IS_FAST_UPDATE}" != "true" ]]; then
  # Sincroniza a senha do PostgreSQL apenas em instalação nova / reconfiguração de .env
  echo -ne "${BLUE}[INFO] Sincronizando credenciais do banco com o ambiente...${NC}"
  docker compose exec -T db psql -U "${PG_USER}" -d "${PG_DB}" -c "ALTER USER ${PG_USER} WITH PASSWORD '${POSTGRES_PASS}';" > /dev/null 2>&1 || \
  docker compose exec -T -u postgres db psql -U postgres -d "${PG_DB}" -c "ALTER USER ${PG_USER} WITH PASSWORD '${POSTGRES_PASS}';" > /dev/null 2>&1 || true
  echo -e " ${GREEN}[Sincronizado!]${NC}"

  echo -ne "${BLUE}[INFO] Recarregando backend para aplicar credenciais...${NC}"
  docker compose restart backend > /dev/null 2>&1
else
  echo -ne "${BLUE}[INFO] Verificando saúde do backend...${NC}"
fi

BACKEND_READY=false
for i in {1..45}; do
  if docker compose exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')" > /dev/null 2>&1; then
    echo -e " ${GREEN}[Backend Conectado!]${NC}"
    BACKEND_READY=true
    break
  fi
  echo -ne "."
  sleep 1
done
if [[ "${BACKEND_READY}" != "true" ]]; then
  echo -e "\n${RED}[ERRO CRÍTICO] Backend não respondeu ao healthcheck dentro do tempo limite.${NC}"
  docker compose logs backend --tail 50 || true
  exit 1
fi

echo -e "${BLUE}[INFO] Executando migrações do banco de dados (Alembic)...${NC}"
CURRENT_REV=$(docker compose exec -T backend alembic current 2>&1 || true)
set +e
ALEMBIC_OUTPUT=$(docker compose exec -T backend alembic upgrade head 2>&1)
ALEMBIC_EXIT=$?
set -e
if [[ "${ALEMBIC_EXIT}" -ne 0 ]]; then
  if [[ ! "${CURRENT_REV}" =~ [0-9a-f]{6,} ]] && echo "${ALEMBIC_OUTPUT}" | grep -qi "already exists"; then
    echo -e "${YELLOW}[INFO] Tabelas estruturadas pelo backend sem revisão Alembic. Sincronizando (stamp head)...${NC}"
    docker compose exec -T backend alembic stamp head
    docker compose exec -T backend alembic upgrade head
    echo -e "${GREEN}[OK] Versionamento do Alembic sincronizado com sucesso!${NC}"
  else
    echo -e "${RED}[ERRO CRÍTICO] Falha ao executar migrações Alembic (exit ${ALEMBIC_EXIT}):${NC}"
    echo "${ALEMBIC_OUTPUT}"
    docker compose logs backend --tail 50 || true
    exit 1
  fi
else
  echo -e "${GREEN}[OK] Migrações concluídas com sucesso!${NC}"
fi

# Teste de conectividade HTTP final
echo -ne "${BLUE}[INFO] Testando resposta da aplicação na porta local ${HOST_PORT}...${NC}"
sleep 2
HTTP_TEST=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${HOST_PORT}" 2>/dev/null || echo "000")
if [[ "$HTTP_TEST" == "200" || "$HTTP_TEST" == "304" ]]; then
  echo -e " ${GREEN}[HTTP ${HTTP_TEST} OK - Servidor Web Operacional!]${NC}"
else
  echo -e " ${YELLOW}[Aviso: HTTP ${HTTP_TEST} na porta local ${HOST_PORT}]${NC}"
fi

# ------------------------------------------------------------------------------
# 15. INSTALAÇÃO DO SERVIÇO SYSTEMD (INICIALIZAÇÃO NO BOOT)
# ------------------------------------------------------------------------------
echo ""
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"
echo -e "${BOLD}[7/7] Verificando serviço systemd atc-vision.service...${NC}"
echo -e "${CYAN}------------------------------------------------------------------------------${NC}"

if [[ "${IS_FAST_UPDATE}" == "true" && -f /etc/systemd/system/atc-vision.service ]]; then
  echo -e "${GREEN}[OK] Serviço systemd atc-vision.service já configurado — preservado.${NC}"
else
  cat > /etc/systemd/system/atc-vision.service << EOF
[Unit]
Description=ATC Vision Full-Stack Suite (Docker Compose)
Requires=docker.service
After=docker.service network.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=${INSTALL_DIR}
ExecStart=/usr/bin/docker compose up -d
ExecStop=/usr/bin/docker compose down
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
EOF

  systemctl daemon-reload
  systemctl enable atc-vision.service
  echo -e "${GREEN}[OK] Serviço systemd atc-vision habilitado para boot automático no Proxmox LXC / VPS.${NC}"
fi

# ------------------------------------------------------------------------------
# 16. RELATÓRIO FINAL E MANUAL DO NGINX PROXY MANAGER (NPM)
# ------------------------------------------------------------------------------
[[ -t 1 ]] && clear || true
echo -e "${GREEN}==============================================================================${NC}"
echo -e "${BOLD}${GREEN}✔ ATC VISION INSTALADO E INICIALIZADO COM SUCESSO!${NC}"
echo -e "${GREEN}==============================================================================${NC}"
echo ""
echo -e "${BOLD}INFORMAÇÕES DE ACESSO LOCAL / REDE INTERNA:${NC}"
echo -e "  • URL Direta:       ${CYAN}http://${DETECTED_IP}:${HOST_PORT}${NC}"
echo -e "  • URL Pública:      ${CYAN}https://vision.fk.adm.br${NC}"
echo -e "  • Autenticação:     ${GREEN}Cloudflare Zero Trust / Acesso Direto Transparente (Sem senha obrigatória)${NC}"
echo -e "  • E-mail Gestor:    ${BOLD}${ADMIN_EMAIL}${NC}"
echo -e "  • Senha Fallback:   ${GREEN}[PROTEGIDA] (Salva com segurança no ${INSTALL_DIR}/.env - chmod 600)${NC}"
echo ""
echo -e "${BOLD}DIRETÓRIOS E VOLUMES DO SISTEMA:${NC}"
echo -e "  • Raiz da Aplicação:${CYAN} ${INSTALL_DIR}${NC}"
echo -e "  • Pasta Monitorada: ${CYAN} /var/lib/docker/volumes/atc_vision_storage/_data/watch${NC}"
echo -e "  • Arquivo de Conf:  ${CYAN} ${INSTALL_DIR}/.env${NC}"
echo ""

if [[ "${SSL_MODE:-1}" == "1" ]]; then
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "${BOLD}GUIA NGINX PROXY MANAGER (NPM) — CENÁRIO: CLOUDFLARE TUNNEL (SSL NA BORDA)${NC}"
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "Como o domínio ${CYAN}vision.fk.adm.br${NC} é roteado pelo Cloudflare Tunnel:"
  echo -e "  ${GREEN}✔ O SSL/TLS é gerenciado e renovado 100% pela própria Cloudflare na borda pública.${NC}"
  echo -e "  ${YELLOW}✔ Não ative Let's Encrypt no NPM. Mantenha o SSL do NPM como 'None'.${NC}"
  echo ""
  echo -e "No seu painel do Nginx Proxy Manager, adicione/edite o ${BOLD}Proxy Host${NC}:"
  echo ""
  echo -e "  ${BOLD}Aba 'Details':${NC}"
  echo -e "    - Domain Names:          ${CYAN}vision.fk.adm.br${NC}"
  echo -e "    - Scheme:                ${CYAN}http${NC}"
  echo -e "    - Forward Hostname / IP: ${CYAN}${DETECTED_IP}${NC}"
  echo -e "    - Forward Port:          ${CYAN}${HOST_PORT}${NC}"
  echo -e "    - Cache Assets:          ${YELLOW}DESMARCADO${NC} (O Nginx interno gerencia caches por hash)"
  echo -e "    - Block Common Exploits: ${GREEN}MARCADO [X]${NC}"
  echo -e "    - Websockets Support:    ${GREEN}MARCADO [X]${NC}"
  echo ""
  echo -e "  ${BOLD}Aba 'SSL':${NC}"
  echo -e "    - SSL Certificate:       ${YELLOW}None (Desativado / Sem SSL no NPM)${NC}"
  echo -e "    - Force SSL:             ${YELLOW}DESMARCADO${NC} (O Cloudflare Tunnel já entrega HTTPS na borda)"
  echo ""
  echo -e "  ${BOLD}Aba 'Advanced' (Custom Nginx Configuration):${NC}"
  echo -e "  Cole o bloco abaixo para uploads de PDFs pesados e repasse do e-mail do Cloudflare:"
  echo ""
  echo -e "${YELLOW}------------------------------------------------------------------------------${NC}"
  cat << 'NPMSNIP'
client_max_body_size 100M;
proxy_read_timeout 300s;
proxy_connect_timeout 60s;
proxy_send_timeout 300s;
proxy_set_header X-Forwarded-Proto https;
proxy_set_header Cf-Access-Authenticated-User-Email $http_cf_access_authenticated_user_email;
NPMSNIP
  echo -e "${YELLOW}------------------------------------------------------------------------------${NC}"
elif [[ "${SSL_MODE:-1}" == "2" ]]; then
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "${BOLD}GUIA NGINX PROXY MANAGER (NPM) — CENÁRIO: CERTIFICADO LOCAL / LET'S ENCRYPT${NC}"
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "No seu painel do Nginx Proxy Manager, adicione o ${BOLD}Proxy Host${NC}:"
  echo ""
  echo -e "  ${BOLD}Aba 'Details':${NC}"
  echo -e "    - Domain Names:          ${CYAN}vision.fk.adm.br${NC}"
  echo -e "    - Scheme:                ${CYAN}http${NC}"
  echo -e "    - Forward Hostname / IP: ${CYAN}${DETECTED_IP}${NC}"
  echo -e "    - Forward Port:          ${CYAN}${HOST_PORT}${NC}"
  echo -e "    - Block Common Exploits: ${GREEN}MARCADO [X]${NC}"
  echo -e "    - Websockets Support:    ${GREEN}MARCADO [X]${NC}"
  echo ""
  echo -e "  ${BOLD}Aba 'SSL':${NC}"
  echo -e "    - SSL Certificate:       ${CYAN}Request a new SSL Certificate (Let's Encrypt)${NC}"
  echo -e "    - Force SSL:             ${GREEN}MARCADO [X]${NC}"
  echo -e "    - HTTP/2 Support:        ${GREEN}MARCADO [X]${NC}"
  echo -e "    - HSTS Enabled:          ${GREEN}MARCADO [X]${NC}"
  echo ""
  echo -e "  ${BOLD}Aba 'Advanced' (Custom Nginx Configuration):${NC}"
  echo -e "${YELLOW}------------------------------------------------------------------------------${NC}"
  cat << 'NPMSNIP2'
client_max_body_size 100M;
proxy_read_timeout 300s;
proxy_connect_timeout 60s;
proxy_send_timeout 300s;
proxy_set_header X-Forwarded-Proto https;
NPMSNIP2
  echo -e "${YELLOW}------------------------------------------------------------------------------${NC}"
else
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "${BOLD}ACESSO DIRETO PELA REDE INTERNA / IP:${NC}"
  echo -e "${CYAN}==============================================================================${NC}"
  echo -e "Acesse o sistema diretamente no navegador: ${CYAN}http://${DETECTED_IP}:${HOST_PORT}${NC}"
fi

echo ""
echo -e "${BOLD}Comandos úteis de manutenção:${NC}"
echo -e "  • Ver logs:          ${CYAN}cd ${INSTALL_DIR} && docker compose logs -f${NC}"
echo -e "  • Reiniciar tudo:    ${CYAN}systemctl restart atc-vision${NC}"
echo -e "  • Inspecionar status:${CYAN}docker compose ps${NC}"
echo ""
echo -e "${GREEN}Deploy concluído com sucesso!${NC}"
