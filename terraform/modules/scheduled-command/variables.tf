variable "name" {
  description = "Name for the schedule rule and its IAM role (e.g. trigpointing-production-photo-housekeeping)"
  type        = string
}

variable "description" {
  description = "What the scheduled command does"
  type        = string
}

variable "schedule_expression" {
  description = "EventBridge schedule expression, e.g. cron(30 4 * * ? *)"
  type        = string
}

variable "enabled" {
  description = "Whether the schedule is active"
  type        = bool
  default     = true
}

variable "cluster_arn" {
  description = "ARN of the ECS cluster to run the task in"
  type        = string
}

variable "task_definition_arn" {
  description = "Task definition to run (normally the API service's)"
  type        = string
}

variable "container_name" {
  description = "Name of the container in the task definition whose command is overridden"
  type        = string
}

variable "command" {
  description = "Command to run instead of the container's default"
  type        = list(string)
}

variable "subnet_ids" {
  description = "Subnets for the task"
  type        = list(string)
}

variable "security_group_ids" {
  description = "Security groups for the task (normally the API service's)"
  type        = list(string)
}

variable "task_role_arn" {
  description = "Task role of the task definition (EventBridge must be allowed to pass it)"
  type        = string
}

variable "execution_role_arn" {
  description = "Execution role of the task definition (EventBridge must be allowed to pass it)"
  type        = string
}
