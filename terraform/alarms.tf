# ---------- droits de publication sur le topic d'alertes
resource "aws_sns_topic_policy" "alertes" {
  arn = aws_sns_topic.alertes.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "EventsEtCloudWatch"
        Effect    = "Allow"
        Principal = { Service = ["events.amazonaws.com", "cloudwatch.amazonaws.com"] }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.alertes.arn
      },
      {
        Sid       = "Compte"
        Effect    = "Allow"
        Principal = { AWS = "*" }
        Action    = ["sns:Publish", "sns:Subscribe", "sns:GetTopicAttributes"]
        Resource  = aws_sns_topic.alertes.arn
        Condition = { StringEquals = { "AWS:SourceOwner" = data.aws_caller_identity.me.account_id } }
      }
    ]
  })
}

# ---------- alarme : DLQ non vide
resource "aws_cloudwatch_metric_alarm" "dlq" {
  for_each            = toset(local.domaines)
  alarm_name          = "fedmesh-dlq-non-vide-${each.key}-tf"
  alarm_description   = "Des fichiers du domaine ${each.key} sont en echec dans la DLQ"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dlq[each.key].name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alertes.arn]
  tags                = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
}

# ---------- alarme : Step Functions en echec
locals {
  sfn_arns = merge(
    { for d in local.domaines : "pipeline-${d}" => aws_sfn_state_machine.pipeline[d].arn },
    { plan-fl = aws_sfn_state_machine.plan.arn }
  )
}

resource "aws_cloudwatch_metric_alarm" "sfn" {
  for_each            = local.sfn_arns
  alarm_name          = "fedmesh-sfn-echec-${each.key}-tf"
  alarm_description   = "Une execution Step Functions a echoue : ${each.key}"
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  dimensions          = { StateMachineArn = each.value }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alertes.arn]
  tags                = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

# ---------- alerte : job Glue en echec
resource "aws_cloudwatch_event_rule" "glue_echec" {
  name = "glue-echec-tf"
  event_pattern = jsonencode({
    source        = ["aws.glue"]
    "detail-type" = ["Glue Job State Change"]
    detail = {
      jobName = [for d in local.domaines : aws_glue_job.etl[d].name]
      state   = ["FAILED", "TIMEOUT", "ERROR"]
    }
  })
}

resource "aws_cloudwatch_event_target" "glue_echec" {
  rule = aws_cloudwatch_event_rule.glue_echec.name
  arn  = aws_sns_topic.alertes.arn
}

# ---------- planificateur du plan FL (T3), desactive par defaut
resource "aws_cloudwatch_event_rule" "plan_hebdo" {
  name                = "plan-fl-hebdo-tf"
  description         = "Lance fedmesh-plan-fl-tf chaque semaine (desactive par defaut)"
  schedule_expression = "rate(7 days)"
  state               = "DISABLED"
}

resource "aws_cloudwatch_event_target" "plan_hebdo" {
  rule     = aws_cloudwatch_event_rule.plan_hebdo.name
  arn      = aws_sfn_state_machine.plan.arn
  role_arn = local.lab_role
  input    = jsonencode({ n_rounds = 3, epochs = "50", lr = "0.5" })
}