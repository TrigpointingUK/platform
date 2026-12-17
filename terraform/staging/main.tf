resource "aws_cloudwatch_log_group" "app" {
  name              = "/aws/ecs/${var.project_name}-${var.environment}"
  retention_in_days = 7

  tags = {
    Name = "${var.project_name}-${var.environment}-logs"
  }
}

module "cloudflare" {
  source = "../modules/cloudflare"

  project_name          = var.project_name
  environment           = var.environment
  vpc_id                = data.terraform_remote_state.common.outputs.vpc_id
  enable_cloudflare_ssl = var.enable_cloudflare_ssl
  alb_security_group_id = data.terraform_remote_state.common.outputs.alb_security_group_id
}

# Allow FastAPI ECS tasks to access Valkey
resource "aws_security_group_rule" "fastapi_to_valkey" {
  type                     = "ingress"
  from_port                = 6379
  to_port                  = 6379
  protocol                 = "tcp"
  source_security_group_id = module.cloudflare.ecs_security_group_id
  security_group_id        = data.terraform_remote_state.common.outputs.valkey_security_group_id
  description              = "Valkey from FastAPI ${var.environment} ECS tasks"
}

# Allow FastAPI ECS tasks to access Tiles EFS
resource "aws_security_group_rule" "fastapi_to_tiles_efs" {
  type                     = "ingress"
  from_port                = 2049
  to_port                  = 2049
  protocol                 = "tcp"
  source_security_group_id = module.cloudflare.ecs_security_group_id
  security_group_id        = data.terraform_remote_state.common.outputs.tiles_efs_security_group_id
  description              = "NFS from FastAPI ${var.environment} ECS tasks"
}

# ElastiCache security group rule (COMMENTED OUT - ElastiCache removed)
# resource "aws_security_group_rule" "fastapi_to_elasticache" {
#   type                     = "ingress"
#   from_port                = 6379
#   to_port                  = 6379
#   protocol                 = "tcp"
#   source_security_group_id = module.cloudflare.ecs_security_group_id
#   security_group_id        = data.terraform_remote_state.common.outputs.elasticache_security_group_id
#   description              = "Valkey from FastAPI ${var.environment} ECS tasks"
# }

module "target_group" {
  source = "../modules/target-group"

  project_name      = var.project_name
  environment       = var.environment
  vpc_id            = data.terraform_remote_state.common.outputs.vpc_id
  alb_listener_arn  = data.terraform_remote_state.common.outputs.https_listener_arn
  domain_name       = "api.trigpointing.me"
  priority          = 100
  health_check_path = "/health"
}

module "certificate" {
  source = "../modules/certificate"

  project_name           = var.project_name
  environment            = var.environment
  listener_arn           = data.terraform_remote_state.common.outputs.https_listener_arn
  domain_name            = var.domain_name
  enable_cloudflare_ssl  = var.enable_cloudflare_ssl
  cloudflare_origin_cert = var.cloudflare_origin_cert
  cloudflare_origin_key  = var.cloudflare_origin_key
}

module "secrets" {
  source = "../modules/secrets"

  project_name                 = var.project_name
  environment                  = var.environment
  ecs_task_role_name           = data.terraform_remote_state.common.outputs.ecs_task_role_name
  ecs_task_execution_role_name = data.terraform_remote_state.common.outputs.ecs_task_execution_role_arn
}

# ECS Service module
module "ecs_service" {
  source = "../modules/ecs-service"

  project_name                 = var.project_name
  environment                  = var.environment
  service_name                 = "fastapi-${var.environment}-service"
  aws_region                   = var.aws_region
  container_image              = var.container_image
  cpu                          = var.cpu
  memory                       = var.memory
  desired_count                = var.desired_count
  min_capacity                 = var.min_capacity
  max_capacity                 = var.max_capacity
  cpu_target_value             = var.cpu_target_value
  memory_target_value          = var.memory_target_value
  ecs_cluster_id               = data.terraform_remote_state.common.outputs.ecs_cluster_id
  ecs_cluster_name             = data.terraform_remote_state.common.outputs.ecs_cluster_name
  ecs_task_execution_role_arn  = data.terraform_remote_state.common.outputs.ecs_task_execution_role_arn
  ecs_task_execution_role_name = data.terraform_remote_state.common.outputs.ecs_task_execution_role_name
  ecs_task_role_arn            = data.terraform_remote_state.common.outputs.ecs_task_role_arn
  ecs_task_role_name           = data.terraform_remote_state.common.outputs.ecs_task_role_name
  ecs_security_group_id        = module.cloudflare.ecs_security_group_id
  private_subnet_ids           = data.terraform_remote_state.common.outputs.private_subnet_ids
  target_group_arn             = module.target_group.target_group_arn
  alb_listener_arn             = data.terraform_remote_state.common.outputs.https_listener_arn
  alb_rule_priority            = 101
  secrets_arn                  = module.secrets.secrets_arn
  credentials_secret_arn       = data.aws_secretsmanager_secret.postgres_credentials.arn
  cloudwatch_log_group_name    = aws_cloudwatch_log_group.app.name
  log_level                    = var.log_level
  cors_origins                 = var.cors_origins
  db_pool_size                 = var.db_pool_size
  db_pool_max_overflow         = var.db_pool_max_overflow
  db_pool_recycle              = var.db_pool_recycle
  profiling_enabled            = var.profiling_enabled
  profiling_default_format     = var.profiling_default_format
  redis_url                    = "redis://${data.terraform_remote_state.common.outputs.valkey_endpoint}:${data.terraform_remote_state.common.outputs.valkey_port}"
  efs_file_system_id           = data.terraform_remote_state.common.outputs.tiles_efs_file_system_id
  efs_access_point_id          = data.terraform_remote_state.common.outputs.tiles_efs_access_point_id
  photos_s3_bucket             = var.photos_s3_bucket
  photos_server_id             = var.photos_server_id
  avatars_s3_bucket            = var.avatars_s3_bucket
  opengraph_s3_bucket          = var.opengraph_s3_bucket
  fastapi_public_url           = "https://${var.domain_name}"

  # Photo hide/restore purges (terraform/common/photo-storage.tf). try() keeps this
  # stack planning cleanly if it is applied before common has these outputs.
  photos_cloudfront_distribution_id = try(data.terraform_remote_state.common.outputs.photos_cloudfront_distribution_ids["staging"], "")
  photos_cloudflare_zone_id         = data.terraform_remote_state.common.outputs.cloudflare_zone_id_staging
  photo_cdn_purge_secret_arn        = try(data.terraform_remote_state.common.outputs.photo_cdn_purge_secret_arn, "")

  # Photos hidden for PHOTO_DELETION_PERIOD_DAYS get delete markers. Both buckets
  # are versioned and the task role cannot delete versions, so this stays undoable.
  photo_hard_delete_dry_run = false
}

# Daily photo housekeeping (api/commands/photo_housekeeping.py): hide deleted
# photos that are still public, and email the hard-delete report. Runs in the API's
# own task definition so it shares its image, settings, secrets and network access.
module "photo_housekeeping" {
  source = "../modules/scheduled-command"

  name                = "${var.project_name}-${var.environment}-photo-housekeeping"
  description         = "Hide deleted photos and report those due for hard deletion"
  schedule_expression = "cron(15 4 * * ? *)"
  cluster_arn         = data.terraform_remote_state.common.outputs.ecs_cluster_id
  task_definition_arn = module.ecs_service.task_definition_arn
  container_name      = "${var.project_name}-app"
  command             = ["python", "-m", "api.commands.photo_housekeeping"]
  subnet_ids          = data.terraform_remote_state.common.outputs.private_subnet_ids
  security_group_ids  = [module.cloudflare.ecs_security_group_id]
  task_role_arn       = data.terraform_remote_state.common.outputs.ecs_task_role_arn
  execution_role_arn  = data.terraform_remote_state.common.outputs.ecs_task_execution_role_arn
}

module "monitoring" {
  source = "../monitoring"

  project_name       = var.project_name
  environment        = var.environment
  aws_region         = var.aws_region
  log_retention_days = 7
}
