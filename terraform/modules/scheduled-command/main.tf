# Run a one-off command in an existing ECS task definition on a schedule.
#
# EventBridge starts a Fargate task from the given task definition (normally the
# API service's own), overriding only the container command. The task therefore
# gets the service's image, environment, secrets, task role and security group,
# so a scheduled job can never drift from the API it belongs to.

resource "aws_iam_role" "events" {
  name = "${var.name}-events"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })

  tags = {
    Name = "${var.name}-events"
  }
}

resource "aws_iam_role_policy" "events" {
  name = "${var.name}-run-task"
  role = aws_iam_role.events.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "ecs:RunTask"
        # Any revision of the family, so a new revision does not break the schedule.
        Resource = "${replace(var.task_definition_arn, "/:\\d+$/", "")}:*"
        Condition = {
          ArnLike = {
            "ecs:cluster" = var.cluster_arn
          }
        }
      },
      {
        Effect   = "Allow"
        Action   = "iam:PassRole"
        Resource = [var.task_role_arn, var.execution_role_arn]
      }
    ]
  })
}

resource "aws_cloudwatch_event_rule" "schedule" {
  name                = var.name
  description         = var.description
  schedule_expression = var.schedule_expression
  state               = var.enabled ? "ENABLED" : "DISABLED"

  tags = {
    Name = var.name
  }
}

resource "aws_cloudwatch_event_target" "ecs" {
  rule     = aws_cloudwatch_event_rule.schedule.name
  arn      = var.cluster_arn
  role_arn = aws_iam_role.events.arn

  ecs_target {
    task_definition_arn = var.task_definition_arn
    task_count          = 1
    launch_type         = "FARGATE"

    network_configuration {
      subnets          = var.subnet_ids
      security_groups  = var.security_group_ids
      assign_public_ip = false
    }
  }

  input = jsonencode({
    containerOverrides = [
      {
        name    = var.container_name
        command = var.command
      }
    ]
  })
}
