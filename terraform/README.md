# AlphaIntelAI — AWS deployment with Terraform

This folder provisions **VPC + EC2 + RDS PostgreSQL + S3** for AlphaIntelAI.

## Architecture

```text
Internet
   │
   ▼
EC2 (t3.xlarge) — Docker Compose
   ├── frontend-prod (nginx :80)  →  /api → FastAPI
   ├── api (FastAPI)
   ├── qdrant (vectors)
   ├── neo4j (graph)
   └── telegram-bot (optional)

RDS PostgreSQL (private subnet)
S3 bucket (PDF documents) — EC2 IAM role access
Groq API (external)
```

## Prerequisites

1. **AWS account** with billing enabled
2. **AWS CLI** configured: `aws configure`
3. **Terraform** ≥ 1.5: https://developer.hashicorp.com/terraform/install
4. **EC2 key pair** in your region (EC2 → Key Pairs → Create)
5. **Groq API key** in `.env` or `terraform.tfvars`

## Quick start

```powershell
cd D:\AI_duedeligence_proj\terraform

# 1. Copy and edit secrets
copy terraform.tfvars.example terraform.tfvars
# Edit: key_pair_name, ssh_allowed_cidr, groq_api_key

# 2. Initialize Terraform
terraform init

# 3. Preview what will be created (~$50–80/month if left running)
terraform plan

# 4. Create infrastructure (takes ~10–15 min for RDS)
terraform apply

# 5. Note outputs
terraform output app_url
terraform output ssh_command
```

## Deploy application code

**Option A — Git clone on boot**  
Set `github_repo_url` in `terraform.tfvars` and run `terraform apply` (recreates EC2 if user-data changes).

**Option B — Manual upload (if repo is private)**

```powershell
# From project root (replace IP and key path)
scp -i C:\path\to\key.pem -r D:\AI_duedeligence_proj\* ec2-user@<EC2_IP>:/opt/alphaintelai/

ssh -i C:\path\to\key.pem ec2-user@<EC2_IP>
cd /opt/alphaintelai
sudo docker compose -f docker-compose.yml -f docker-compose.aws.yml up -d --build
sudo docker compose exec api alembic upgrade head
```

## URLs after deploy

| Service | URL |
|---------|-----|
| Dashboard | `http://<EC2_PUBLIC_IP>/` |
| API docs | `http://<EC2_PUBLIC_IP>/api/docs` |

## Terraform files

| File | Purpose |
|------|---------|
| `versions.tf` | Provider versions |
| `variables.tf` | Inputs (region, keys, instance size) |
| `vpc.tf` | VPC, subnets, routing |
| `security_groups.tf` | Firewall rules |
| `rds.tf` | Managed PostgreSQL |
| `s3.tf` | Document storage bucket |
| `iam.tf` | EC2 role for S3 access |
| `ec2.tf` | App server + Elastic IP |
| `user-data.sh.tpl` | Bootstrap script (Docker install) |
| `outputs.tf` | IPs, URLs, passwords |

## Cost estimate (ap-south-1, always on)

| Resource | Approx/month |
|----------|----------------|
| EC2 t3.xlarge | ~$120 |
| RDS db.t3.micro | ~$15 |
| S3 + data transfer | ~$1–5 |
| Elastic IP (attached) | free when attached |

**Save money:** use `t3.large` (8GB) if RAM is tight; stop EC2 when not demoing.

## Destroy (stop billing)

```powershell
terraform destroy
```

## Remote state (recommended for team/viva)

Uncomment `backend "s3"` in `versions.tf` and create:

- S3 bucket for `terraform.tfstate`
- DynamoDB table `terraform-locks` for state locking

## HTTPS / custom domain (later)

1. Register domain in Route 53
2. Point A record to Elastic IP
3. Add ACM certificate + ALB, or use Caddy on EC2
4. Set `app_domain = "https://yourdomain.com"` in `terraform.tfvars`

## Viva one-liner

> “We use Terraform to provision AWS VPC, EC2, RDS, and S3 as code. The app runs in Docker on EC2; Postgres is managed by RDS; PDFs go to S3; Groq handles LLM inference.”
