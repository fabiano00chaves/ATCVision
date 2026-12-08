# ==============================================================================
# ATC VISION - SCRIPT SEGURO DE ENVIO (PUSH) PARA O GITHUB (POWERSHELL)
# ==============================================================================

[CmdletBinding()]
param(
    [string]$CommitMessage = "feat: implantacao e atualizacao do sistema ATC Vision Full-Stack",
    [switch]$Force
)

$ErrorActionPreference = "Continue"

Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host "       ATC VISION - ENVIO SEGURO PARA O REPOSITORIO GITHUB                    " -ForegroundColor Cyan
Write-Host "==============================================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Verificar se o arquivo .env existe
$envFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path $envFile)) {
    Write-Host "[ERRO CRITICO] Arquivo .env nao encontrado na raiz do projeto!" -ForegroundColor Red
    Write-Host "Crie o arquivo .env a partir de .env.example e preencha suas variaveis." -ForegroundColor Yellow
    exit 1
}

# 2. Carregar variaveis do .env com seguranca (parsing linha por linha)
$envLines = Get-Content $envFile -Encoding UTF8
$repoUrl = ""
$username = ""
$token = ""
$branch = "main"

foreach ($line in $envLines) {
    $trimmed = $line.Trim().TrimStart([char]0xFEFF)
    if ($trimmed.StartsWith("#") -or [string]::IsNullOrWhiteSpace($trimmed)) { continue }
    if ($trimmed -match '^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        $k = $matches[1].Trim()
        $v = $matches[2].Trim()
        if (($v.StartsWith('"') -and $v.EndsWith('"') -and $v.Length -ge 2) -or
            ($v.StartsWith("'") -and $v.EndsWith("'") -and $v.Length -ge 2)) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        switch ($k) {
            "GITHUB_REPO_URL" { $repoUrl = $v }
            "GITHUB_USERNAME" { $username = $v }
            "GITHUB_TOKEN"    { $token = $v }
            "GITHUB_BRANCH"   { if (-not [string]::IsNullOrWhiteSpace($v)) { $branch = $v } }
        }
    }
}

# 3. Validacao dos campos obrigatorios e identidade Git
if ([string]::IsNullOrWhiteSpace($repoUrl) -or ($repoUrl -like '*SEU_USUARIO*') -or ($repoUrl -notmatch '^https://')) {
    Write-Host "[ERRO] GITHUB_REPO_URL nao configurado corretamente no .env!" -ForegroundColor Red
    Write-Host "Defina uma URL HTTPS valida (ex: https://github.com/usuario/ATC_Vision.git)" -ForegroundColor Yellow
    exit 1
}

if ([string]::IsNullOrWhiteSpace($token) -or ($token -like '*ghp_SEU_TOKEN*')) {
    Write-Host "[ERRO] GITHUB_TOKEN nao configurado no .env!" -ForegroundColor Red
    Write-Host "Gere um Personal Access Token (PAT) no GitHub com escopo 'repo' e cole no .env" -ForegroundColor Yellow
    Write-Host "Acesse: https://github.com/settings/tokens" -ForegroundColor Cyan
    exit 1
}

if ([string]::IsNullOrWhiteSpace($username) -or ($username -like '*SEU_USUARIO*')) {
    if ($repoUrl -match 'github\.com/([^/]+)/') {
        $username = $matches[1]
    } else {
        $username = "git"
    }
}

$gitUserName = (& git config user.name 2>$null | Out-String).Trim()
$gitUserEmail = (& git config user.email 2>$null | Out-String).Trim()
if ([string]::IsNullOrWhiteSpace($gitUserName) -or [string]::IsNullOrWhiteSpace($gitUserEmail)) {
    Write-Host "[ERRO] Identidade Git local (user.name / user.email) nao configurada!" -ForegroundColor Red
    Write-Host "Configure antes de enviar:" -ForegroundColor Yellow
    Write-Host '  git config user.name "Seu Nome"' -ForegroundColor Yellow
    Write-Host '  git config user.email "seu@email.com"' -ForegroundColor Yellow
    exit 1
}

# 4. Verificacao de Seguranca Anti-Vazamento (Zero-Leakage Check)
Write-Host "[1/5] Executando auditoria de seguranca anti-vazamento..." -ForegroundColor Blue

& git check-ignore -q .env 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERRO DE SEGURANCA MAXIMA] O arquivo .env NAO esta protegido pelo .gitignore!" -ForegroundColor Red
    Write-Host "Abortando imediatamente para prevenir vazamento de credenciais na nuvem." -ForegroundColor Red
    exit 1
}
Write-Host "  [OK] O arquivo .env esta rigorosamente protegido pelo .gitignore." -ForegroundColor Green

$trackedEnv = (& git ls-files .env 2>$null | Out-String).Trim()
if (-not [string]::IsNullOrWhiteSpace($trackedEnv)) {
    Write-Host "  [ALERTA] .env foi rastreado anteriormente! Removendo do indice do Git..." -ForegroundColor Yellow
    & git rm --cached --quiet .env
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERRO] Falha ao remover .env do indice do Git." -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

# 5. Inicializacao e verificacao da branch local
Write-Host "[2/5] Verificando repositorio Git local..." -ForegroundColor Blue
if (-not (Test-Path (Join-Path $PSScriptRoot ".git"))) {
    & git init -b $branch
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERRO] Falha ao inicializar o repositorio Git." -ForegroundColor Red
        exit $LASTEXITCODE
    }
    Write-Host "  [OK] Repositorio Git inicializado na branch '$branch'." -ForegroundColor Green
} else {
    & git rev-parse --verify HEAD 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        # HEAD nao nascido (repositorio recem-inicializado sem commits)
        & git symbolic-ref HEAD "refs/heads/$branch"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERRO] Falha ao definir branch inicial '$branch'." -ForegroundColor Red
            exit $LASTEXITCODE
        }
        Write-Host "  [OK] Branch inicial definida para '$branch'." -ForegroundColor Green
    } else {
        $currentBranch = (& git rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim()
        if ($currentBranch -ne $branch) {
            Write-Host "[ERRO] A branch atual e '$currentBranch', diferente de GITHUB_BRANCH='$branch' no .env!" -ForegroundColor Red
            Write-Host "Troque de branch (git checkout $branch) ou ajuste GITHUB_BRANCH no .env antes de continuar." -ForegroundColor Yellow
            exit 1
        }
        Write-Host "  [OK] Branch ativa confirmada: '$branch'." -ForegroundColor Green
    }
}

# 6. Configurar o Remote Origin com a URL LIMPA (sem token embutido!)
$cleanRepoUrl = $repoUrl -replace 'https?://[^@]+@', 'https://'
$remotes = & git remote
if ($remotes -contains 'origin') {
    & git remote set-url origin $cleanRepoUrl
} else {
    & git remote add origin $cleanRepoUrl
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERRO] Falha ao configurar o remoto 'origin'." -ForegroundColor Red
    exit $LASTEXITCODE
}
Write-Host "  [OK] Remoto 'origin' apontado para: $cleanRepoUrl" -ForegroundColor Green
Write-Host "  [OK] Credenciais NAO foram salvas em .git/config (protecao total)." -ForegroundColor Green

# 7. Preparar arquivos para commit (git add)
Write-Host "[3/5] Indexando arquivos permitidos..." -ForegroundColor Blue
& git add -A
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERRO] Falha ao executar 'git add -A'." -ForegroundColor Red
    exit $LASTEXITCODE
}

# 8. Verificacao final de staged files para garantir que nenhum segredo escapou
$stagedFiles = & git -c core.quotePath=false diff --name-only --cached
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERRO] Falha ao inspecionar arquivos em stage." -ForegroundColor Red
    exit $LASTEXITCODE
}

$leakDetected = $false
foreach ($file in $stagedFiles) {
    if ([string]::IsNullOrWhiteSpace($file)) { continue }
    $norm = $file.Replace('\', '/')
    $isEnvLeak = ($norm -match '(^|/)\.env(\.|$)') -and ($norm -notmatch '(^|/)\.env\.example$')
    $isSensitiveExt = ($norm -imatch '\.(key|pem|pfx|p12|token|pat|db|sqlite3?)$')
    $isSecretJson = ($norm -imatch '(^|/)(credentials|client_secrets)\.json$')
    if ($isEnvLeak -or $isSensitiveExt -or $isSecretJson) {
        Write-Host "[ERRO CRITICO] Arquivo sensivel detectado na area de stage: $file" -ForegroundColor Red
        $leakDetected = $true
    }
}

if ($leakDetected) {
    Write-Host "Cancelando envio. Remova ou ignore os arquivos sensiveis antes de continuar." -ForegroundColor Red
    & git reset --quiet
    exit 1
}

# 9. Mostrar resumo e realizar o Commit
Write-Host "[4/5] Verificando alteracoes e criando commit..." -ForegroundColor Blue
$status = (& git status --porcelain | Out-String).Trim()
if ([string]::IsNullOrWhiteSpace($status)) {
    Write-Host "  [INFO] Nenhuma alteracao pendente para commit." -ForegroundColor Yellow
} else {
    & git status --short
    & git commit -m $CommitMessage
    $commitExit = $LASTEXITCODE
    if ($commitExit -ne 0) {
        Write-Host "[ERRO] Falha ao criar commit (codigo $commitExit)." -ForegroundColor Red
        exit $commitExit
    }
    Write-Host "  [OK] Commit realizado com sucesso." -ForegroundColor Green
}

# 10. Realizar o Push usando header HTTP em variavel de ambiente (sem token na CLI ou em disco)
Write-Host "[5/5] Enviando para o GitHub ($branch)..." -ForegroundColor Blue

$basicAuth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${username}:${token}"))
$pushExit = 1

try {
    $env:GIT_TERMINAL_PROMPT = "0"
    $env:GCM_INTERACTIVE = "never"
    $env:GIT_CONFIG_COUNT = "2"
    $env:GIT_CONFIG_KEY_0 = "credential.helper"
    $env:GIT_CONFIG_VALUE_0 = ""
    $env:GIT_CONFIG_KEY_1 = "http.${cleanRepoUrl}.extraheader"
    $env:GIT_CONFIG_VALUE_1 = "Authorization: Basic $basicAuth"

    if ($Force) {
        & git push --force origin $branch
    } else {
        & git push -u origin $branch
    }
    $pushExit = $LASTEXITCODE
} finally {
    Remove-Item Env:GIT_TERMINAL_PROMPT, Env:GCM_INTERACTIVE, Env:GIT_CONFIG_COUNT, Env:GIT_CONFIG_KEY_0, Env:GIT_CONFIG_VALUE_0, Env:GIT_CONFIG_KEY_1, Env:GIT_CONFIG_VALUE_1 -ErrorAction SilentlyContinue
    $token = $null
    $basicAuth = $null
    [System.GC]::Collect()
}

if ($pushExit -eq 0) {
    # Garante que o upstream aponte apenas para 'origin'
    & git config "branch.$branch.remote" origin
    Write-Host ""
    Write-Host "==============================================================================" -ForegroundColor Green
    Write-Host "       [SUCESSO] PROJETO ENVIADO COM SUCESSO PARA O GITHUB!                   " -ForegroundColor Green
    Write-Host "==============================================================================" -ForegroundColor Green
    Write-Host "Repositorio: $cleanRepoUrl" -ForegroundColor Cyan
    Write-Host "Branch:      $branch" -ForegroundColor Cyan
    Write-Host "Seguranca:   Credenciais mantidas 100% seguras no arquivo local .env" -ForegroundColor Green
    exit 0
} else {
    Write-Host ""
    Write-Host "[ERRO NO PUSH] O Git retornou codigo de erro $pushExit." -ForegroundColor Red
    Write-Host "Dica: se o repositorio remoto contiver commits previos, sincronize antes com:" -ForegroundColor Yellow
    Write-Host "  git pull --rebase origin $branch" -ForegroundColor Yellow
    Write-Host "Somente se desejar sobrescrever o historico remoto, use: .\push_to_github.ps1 -Force" -ForegroundColor DarkYellow
    exit $pushExit
}
