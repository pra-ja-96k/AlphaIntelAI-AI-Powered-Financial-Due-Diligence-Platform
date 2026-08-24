output "app_public_ip" {
  description = "Public IP — open dashboard at http://<ip>/"
  value       = aws_eip.app.public_ip
}

output "app_url" {
  description = "Dashboard URL"
  value       = "http://${aws_eip.app.public_ip}"
}

output "api_docs_url" {
  description = "FastAPI Swagger"
  value       = "http://${aws_eip.app.public_ip}/api/docs"
}

output "rds_endpoint" {
  description = "PostgreSQL endpoint (private — only from EC2)"
  value       = aws_db_instance.postgres.address
}

output "s3_bucket" {
  description = "S3 bucket for company PDFs"
  value       = aws_s3_bucket.documents.bucket
}

output "ec2_instance_id" {
  value = aws_instance.app.id
}

output "ssh_command" {
  description = "SSH into app server (replace path to your .pem)"
  value       = "ssh -i <your-key.pem> ec2-user@${aws_eip.app.public_ip}"
}

output "db_password" {
  description = "RDS password (also embedded in EC2 .env)"
  value       = random_password.db.result
  sensitive   = true
}

output "neo4j_password" {
  value     = local.neo4j_password
  sensitive = true
}

output "next_steps" {
  value = <<-EOT
    1. Open http://${aws_eip.app.public_ip} in your browser.
    2. If the app is empty, upload code: scp/rsync project to ec2-user@${aws_eip.app.public_ip}:/opt/${var.project_name}/
       Then SSH in and run: cd /opt/${var.project_name} && docker compose -f docker-compose.yml -f docker-compose.aws.yml up -d --build
    3. Set github_repo_url in terraform.tfvars for automatic clone on rebuild.
    4. Point a domain to this IP and set app_domain for HTTPS/CORS later.
  EOT
}
