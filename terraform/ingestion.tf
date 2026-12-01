# ---------- alertes
resource "aws_sns_topic" "alertes" {
  name = "fedmesh-alertes-tf"
  tags = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

resource "aws_sns_topic_subscription" "alertes_mail" {
  topic_arn = aws_sns_topic.alertes.arn
  protocol  = "email"
  endpoint  = local.email
}

# ---------- S3 raw -> EventBridge
resource "aws_s3_bucket_notification" "raw" {
  for_each    = toset(local.domaines)
  bucket      = local.buckets["${each.key}-raw"].name
  eventbridge = true
  depends_on  = [terraform_data.bucket]
}

resource "aws_cloudwatch_event_rule" "csv" {
  for_each = toset(local.domaines)
  name     = "csv-depose-${each.key}-tf"
  event_pattern = jsonencode({
    source        = ["aws.s3"]
    "detail-type" = ["Object Created"]
    detail = {
      bucket = { name = [local.buckets["${each.key}-raw"].name] }
      object = { key = [{ prefix = "etudiants/" }] }
    }
  })
}

# ---------- SQS + DLQ
resource "aws_sqs_queue" "dlq" {
  for_each                  = toset(local.domaines)
  name                      = "dlq-${each.key}-tf"
  message_retention_seconds = 1209600
  tags                      = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
}

resource "aws_sqs_queue" "fichiers" {
  for_each                   = toset(local.domaines)
  name                       = "fichiers-${each.key}-tf"
  visibility_timeout_seconds = 180
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[each.key].arn
    maxReceiveCount     = 3
  })
  tags = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
}

resource "aws_sqs_queue_policy" "fichiers" {
  for_each  = toset(local.domaines)
  queue_url = aws_sqs_queue.fichiers[each.key].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.fichiers[each.key].arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.csv[each.key].arn } }
    }]
  })
}

resource "aws_cloudwatch_event_target" "csv_sqs" {
  for_each = toset(local.domaines)
  rule     = aws_cloudwatch_event_rule.csv[each.key].name
  arn      = aws_sqs_queue.fichiers[each.key].arn
}

# ---------- Lambdas
data "archive_file" "ingestion" {
  type        = "zip"
  source_file = "${path.module}/ingestion.py"
  output_path = "${path.module}/ingestion.zip"
}

resource "aws_lambda_function" "demarrer" {
  for_each         = toset(local.domaines)
  function_name    = "fedmesh-demarrer-${each.key}-tf"
  role             = local.lab_role
  runtime          = "python3.12"
  handler          = "ingestion.demarrer"
  filename         = data.archive_file.ingestion.output_path
  source_code_hash = data.archive_file.ingestion.output_base64sha256
  timeout          = 30
  environment {
    variables = { STATE_MACHINE_ARN = aws_sfn_state_machine.pipeline[each.key].arn }
  }
  tags = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
}

resource "aws_lambda_event_source_mapping" "sqs" {
  for_each         = toset(local.domaines)
  event_source_arn = aws_sqs_queue.fichiers[each.key].arn
  function_name    = aws_lambda_function.demarrer[each.key].arn
  batch_size       = 1
  scaling_config {
    maximum_concurrency = 2
  }
}

resource "aws_lambda_function" "catalogue" {
  for_each         = toset(local.domaines)
  function_name    = "fedmesh-catalogue-${each.key}-tf"
  role             = local.lab_role
  runtime          = "python3.12"
  handler          = "ingestion.catalogue"
  filename         = data.archive_file.ingestion.output_path
  source_code_hash = data.archive_file.ingestion.output_base64sha256
  timeout          = 30
  environment {
    variables = { CRAWLER = aws_glue_crawler.curated[each.key].name }
  }
  tags = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
}

# ---------- Glue job reussi -> crawler (T2)
resource "aws_cloudwatch_event_rule" "glue_ok" {
  for_each = toset(local.domaines)
  name     = "glue-reussi-${each.key}-tf"
  event_pattern = jsonencode({
    source        = ["aws.glue"]
    "detail-type" = ["Glue Job State Change"]
    detail = {
      jobName = [aws_glue_job.etl[each.key].name]
      state   = ["SUCCEEDED"]
    }
  })
}

resource "aws_cloudwatch_event_target" "glue_ok" {
  for_each = toset(local.domaines)
  rule     = aws_cloudwatch_event_rule.glue_ok[each.key].name
  arn      = aws_lambda_function.catalogue[each.key].arn
}

resource "aws_lambda_permission" "glue_ok" {
  for_each      = toset(local.domaines)
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.catalogue[each.key].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.glue_ok[each.key].arn
}

# ---------- Step Functions pipeline-<domaine>
resource "aws_sfn_state_machine" "pipeline" {
  for_each = toset(local.domaines)
  name     = "pipeline-${each.key}-tf"
  role_arn = local.lab_role
  type     = "STANDARD"
  tags     = { domaine = each.key, proprietaire = "equipe-data-${each.key}" }
  definition = jsonencode({
    Comment = "Pipeline ${each.key} : ETL + controle qualite + alerte"
    StartAt = "ETL"
    States = {
      ETL = {
        Type       = "Task"
        Resource   = "arn:aws:states:::glue:startJobRun.sync"
        Parameters = { JobName = aws_glue_job.etl[each.key].name }
        ResultPath = "$.etl"
        Retry = [{
          ErrorEquals     = ["Glue.ConcurrentRunsExceededException"]
          IntervalSeconds = 30
          MaxAttempts     = 5
          BackoffRate     = 2
        }]
        Catch = [{ ErrorEquals = ["States.ALL"], ResultPath = "$.erreur", Next = "AlerteEchec" }]
        Next  = "VerifierQuarantine"
      }
      VerifierQuarantine = {
        Type     = "Task"
        Resource = "arn:aws:states:::aws-sdk:s3:listObjectsV2"
        Parameters = {
          Bucket = local.buckets["${each.key}-quarantine"].name
          Prefix = "etudiants/"
        }
        ResultPath = "$.quarantine"
        Catch      = [{ ErrorEquals = ["States.ALL"], ResultPath = "$.erreur", Next = "AlerteEchec" }]
        Next       = "ContratRespecte"
      }
      ContratRespecte = {
        Type    = "Choice"
        Choices = [{ Variable = "$.quarantine.KeyCount", NumericGreaterThan = 0, Next = "AlerteQuarantaine" }]
        Default = "Termine"
      }
      AlerteQuarantaine = {
        Type     = "Task"
        Resource = "arn:aws:states:::sns:publish"
        Parameters = {
          TopicArn = aws_sns_topic.alertes.arn
          Subject  = "FedMesh : contrat non respecte (${each.key})"
          Message  = "Des lignes du domaine ${each.key} ont ete mises en quarantaine."
        }
        ResultPath = null
        Next       = "Termine"
      }
      AlerteEchec = {
        Type     = "Task"
        Resource = "arn:aws:states:::sns:publish"
        Parameters = {
          TopicArn = aws_sns_topic.alertes.arn
          Subject  = "FedMesh : pipeline en echec (${each.key})"
          Message  = "Le pipeline du domaine ${each.key} a echoue."
        }
        ResultPath = null
        Next       = "Echec"
      }
      Termine = { Type = "Succeed" }
      Echec = {
        Type  = "Fail"
        Error = "EchecPipeline"
        Cause = "Le job ETL ou la verification a echoue"
      }
    }
  })
}