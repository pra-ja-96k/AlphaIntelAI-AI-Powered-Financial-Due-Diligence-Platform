variable "aws_region" {
  description = "AWS region (Mumbai recommended for India)"
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Resource name prefix"
  type        = string
  default     = "alphaintelai"
}

variable "environment" {
  description = "Environment tag (dev, staging, prod)"
  type        = string
  default     = "prod"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "ec2_instance_type" {
  description = "EC2 size. Free-tier accounts must use free-tier types (t3.micro / t2.micro). Upgrade account for larger sizes."
  type        = string
  default     = "t3.micro"
}

variable "ec2_volume_size_gb" {
  type    = number
  default = 30
}

variable "key_pair_name" {
  description = "Existing AWS EC2 key pair name for SSH (create in EC2 console first)"
  type        = string
}

variable "ssh_allowed_cidr" {
  description = "Your IP for SSH (e.g. 1.2.3.4/32). Use 0.0.0.0/0 only for quick tests."
  type        = string
  default     = "0.0.0.0/0"
}

variable "db_instance_class" {
  type    = string
  default = "db.t3.micro"
}

variable "db_name" {
  type    = string
  default = "duediligence"
}

variable "db_username" {
  type    = string
  default = "duediligence"
}

variable "groq_api_key" {
  description = "Groq API key for LLM chat/agents"
  type        = string
  sensitive   = true
}

variable "telegram_bot_token" {
  description = "Optional Telegram bot token (leave empty to skip bot)"
  type        = string
  sensitive   = true
  default     = ""
}

variable "neo4j_password" {
  type      = string
  sensitive = true
  default   = ""
}

variable "github_repo_url" {
  description = "Optional: public git URL to clone on first boot (e.g. https://github.com/you/alphaintelai.git)"
  type        = string
  default     = ""
}

variable "app_domain" {
  description = "Optional custom domain for CORS (e.g. https://app.example.com). Leave empty to use EC2 IP."
  type        = string
  default     = ""
}
