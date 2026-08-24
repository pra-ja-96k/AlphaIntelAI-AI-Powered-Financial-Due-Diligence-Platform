resource "aws_eip" "app" {
  domain = "vpc"

  tags = {
    Name = "${var.project_name}-eip"
  }
}

resource "aws_eip_association" "app" {
  instance_id   = aws_instance.app.id
  allocation_id = aws_eip.app.id
}

locals {
  neo4j_password = var.neo4j_password != "" ? var.neo4j_password : random_password.neo4j.result
  database_url   = "postgresql+psycopg2://${var.db_username}:${random_password.db.result}@${aws_db_instance.postgres.address}:5432/${var.db_name}"
  cors_origins   = var.app_domain != "" ? var.app_domain : "http://${aws_eip.app.public_ip}"
}

resource "random_password" "neo4j" {
  length  = 20
  special = false
}

resource "aws_instance" "app" {
  ami                    = data.aws_ami.amazon_linux_2023.id
  instance_type          = var.ec2_instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.ec2.id]
  iam_instance_profile   = aws_iam_instance_profile.ec2.name
  key_name               = var.key_pair_name

  root_block_device {
    volume_size = var.ec2_volume_size_gb
    volume_type = "gp3"
    encrypted   = true
  }

  user_data = templatefile("${path.module}/user-data.sh.tpl", {
    project_name       = var.project_name
    aws_region         = var.aws_region
    database_url       = local.database_url
    s3_bucket          = aws_s3_bucket.documents.bucket
    s3_prefix          = "duediligence"
    groq_api_key       = var.groq_api_key
    telegram_bot_token = var.telegram_bot_token
    neo4j_password     = local.neo4j_password
    cors_origins       = local.cors_origins
    github_repo_url    = var.github_repo_url
    public_ip          = aws_eip.app.public_ip
  })

  user_data_replace_on_change = true

  tags = {
    Name = "${var.project_name}-app"
  }

  depends_on = [aws_db_instance.postgres]
}

data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-*-x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}
