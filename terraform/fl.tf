locals {
  email   = "hadil015t@gmail.com"
  lambdas = ["initialiser", "agreger", "evaluer", "publier"]

  colonnes = [
    { nom = "id_etudiant", type = "string" },
    { nom = "taux_presence", type = "double" },
    { nom = "moyenne", type = "double" },
    { nom = "heures_etude_semaine", type = "double" },
    { nom = "taux_devoirs_rendus", type = "double" },
    { nom = "echecs_precedents", type = "bigint" },
    { nom = "travaille_temps_partiel", type = "bigint" },
    { nom = "echec", type = "bigint" },
  ]
  regles = [
    "IsComplete \"id_etudiant\"",
    "IsUnique \"id_etudiant\"",
    "ColumnValues \"taux_presence\" between 0 and 1",
    "ColumnValues \"moyenne\" between 0 and 20",
    "ColumnValues \"echec\" in [0,1]",
  ]
}

# ---------- code SageMaker -> artifacts bucket
resource "terraform_data" "code" {
  triggers_replace = [
    filemd5("${path.module}/../sagemaker/train.py"),
    filemd5("${path.module}/../sagemaker/requirements.txt"),
    filemd5("${path.module}/../fl_local/fl_core.py"),
  ]
  provisioner "local-exec" {
    command     = "python ../sagemaker/upload_code.py"
    environment = { BUCKET = local.artifacts_bucket }
  }
  depends_on = [terraform_data.artifacts]
}

# ---------- DynamoDB
resource "aws_dynamodb_table" "contrats" {
  name         = "fedmesh_contrats_donnees_tf"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "produit"
  attribute {
    name = "produit"
    type = "S"
  }
  tags = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

resource "aws_dynamodb_table" "runs" {
  name         = "fedmesh_runs_tf"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "domaine"
  range_key    = "horodatage"
  attribute {
    name = "domaine"
    type = "S"
  }
  attribute {
    name = "horodatage"
    type = "S"
  }
  tags = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

resource "aws_dynamodb_table_item" "contrat" {
  for_each   = toset(local.domaines)
  table_name = aws_dynamodb_table.contrats.name
  hash_key   = aws_dynamodb_table.contrats.hash_key
  item = jsonencode({
    produit        = { S = "etudiants_${each.key}" }
    domaine        = { S = each.key }
    proprietaire   = { S = "equipe-data-${each.key}" }
    version        = { S = "1.0" }
    base_glue      = { S = aws_glue_catalog_database.db[each.key].name }
    table_glue     = { S = "etudiants" }
    emplacement    = { S = "s3://${local.buckets["${each.key}-curated"].name}/etudiants/" }
    format         = { S = "parquet" }
    cible          = { S = "echec" }
    colonnes       = { L = [for c in local.colonnes : { M = { nom = { S = c.nom }, type = { S = c.type } } }] }
    regles_qualite = { L = [for r in local.regles : { S = r }] }
  })
}

# ---------- SNS
resource "aws_sns_topic" "publie" {
  name = "fedmesh-modele-publie-tf"
  tags = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

resource "aws_sns_topic_subscription" "mail" {
  topic_arn = aws_sns_topic.publie.arn
  protocol  = "email"
  endpoint  = local.email
}

# ---------- Lambdas
data "archive_file" "lambda" {
  type        = "zip"
  source_file = "${path.module}/../orchestrateur/lambda_function.py"
  output_path = "${path.module}/lambda.zip"
}

resource "aws_lambda_function" "fl" {
  for_each         = toset(local.lambdas)
  function_name    = "fedmesh-fl-${each.key}-tf"
  role             = local.lab_role
  runtime          = "python3.12"
  handler          = "lambda_function.${each.key}"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = 120
  memory_size      = 256
  environment {
    variables = {
      BUCKET        = local.artifacts_bucket
      TABLE_RUNS    = aws_dynamodb_table.runs.name
      SNS_TOPIC_ARN = aws_sns_topic.publie.arn
    }
  }
  tags = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
}

# ---------- Step Functions
resource "aws_sfn_state_machine" "plan" {
  name       = "fedmesh-plan-fl-tf"
  role_arn   = local.lab_role
  type       = "STANDARD"
  definition = file("${path.module}/fl_state_machine_tf.asl.json")
  tags       = { domaine = "plateforme", proprietaire = "equipe-plateforme-fl" }
  depends_on = [aws_lambda_function.fl, terraform_data.code]
}

# ---------- CloudWatch
resource "aws_cloudwatch_dashboard" "gouv" {
  dashboard_name = "fedmesh-gouvernance-tf"
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "metric", x = 0, y = 0, width = 12, height = 6
        properties = {
          title   = "Precision locale par domaine", region = "us-east-1", view = "timeSeries", stat = "Average", period = 300
          metrics = [for d in local.domaines : ["FedMesh", "accuracy_locale", "Domaine", d]]
        }
      },
      {
        type = "metric", x = 12, y = 0, width = 12, height = 6
        properties = {
          title = "Modele global : precision et perte", region = "us-east-1", view = "timeSeries", stat = "Average", period = 300
          metrics = [
            ["FedMesh", "accuracy_globale", "Domaine", "global"],
            ["FedMesh", "loss_globale", "Domaine", "global"]
          ]
        }
      }
    ]
  })
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.plan.arn
}