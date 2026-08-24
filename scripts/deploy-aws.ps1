# Deploy AlphaIntelAI to free-tier EC2 after Terraform apply
# Usage:
#   .\scripts\deploy-aws.ps1 -Ec2Ip 3.111.240.4 -KeyPath "$env:USERPROFILE\.ssh\alphaintel-key.pem"

param(
  [Parameter(Mandatory = $true)]
  [string]$Ec2Ip,
  [Parameter(Mandatory = $true)]
  [string]$KeyPath,
  [string]$RemoteDir = "/opt/alphaintelai",
  [string]$User = "ec2-user",
  [switch]$FullStack  # include Neo4j (needs larger instance)
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

if (-not (Test-Path $KeyPath)) {
  throw "Key file not found: $KeyPath"
}

$composeFiles = if ($FullStack) {
  "-f docker-compose.yml -f docker-compose.aws.yml"
} else {
  "-f docker-compose.yml -f docker-compose.aws.free.yml"
}

Write-Host "=== Syncing project to ${User}@${Ec2Ip}:${RemoteDir} ==="

ssh -i $KeyPath -o StrictHostKeyChecking=accept-new "${User}@${Ec2Ip}" "sudo mkdir -p $RemoteDir && sudo chown -R ${User}:${User} $RemoteDir"

# Prefer tar+scp (works without rsync/WSL)
$tarFile = Join-Path $env:TEMP "alphaintelai-deploy.tgz"
if (Test-Path $tarFile) { Remove-Item $tarFile -Force }

Push-Location $ProjectRoot
try {
  tar -czf $tarFile --exclude=node_modules --exclude=.git --exclude=data --exclude=__pycache__ --exclude=.venv --exclude=backend/.venv --exclude=terraform/.terraform --exclude="*.tfstate*" .
} finally {
  Pop-Location
}

scp -i $KeyPath $tarFile "${User}@${Ec2Ip}:/tmp/alphaintelai-deploy.tgz"

Write-Host "=== Extracting + building on EC2 (this can take 10-20 min) ==="
ssh -i $KeyPath "${User}@${Ec2Ip}" @"
set -e
cd $RemoteDir
tar -xzf /tmp/alphaintelai-deploy.tgz -C $RemoteDir
rm -f /tmp/alphaintelai-deploy.tgz

# Keep existing .env from Terraform bootstrap if present; else fail clearly
if [ ! -f .env ]; then
  echo 'ERROR: /opt/alphaintelai/.env missing. Re-run terraform apply with user-data or create .env manually.'
  exit 1
fi

# Ensure docker is up
sudo systemctl start docker || true
sudo usermod -aG docker $User || true

docker compose $composeFiles up -d --build
sleep 20
docker compose $composeFiles exec -T api alembic upgrade head || true
docker compose $composeFiles ps
echo DONE
"@

Write-Host "Open http://${Ec2Ip}/"
Write-Host "API docs: http://${Ec2Ip}/api/docs"
