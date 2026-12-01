locals {
  lab_role         = "arn:aws:iam::${data.aws_caller_identity.me.account_id}:role/LabRole"
  artifacts_bucket = "fedmesh-fl-artifacts-tf-482915"

  csv_locaux = {
    for d in local.domaines :
    d => "${path.module}/../etudiants/etudiants_${d}.csv"
  }
}

resource "terraform_data" "artifacts" {
  input = local.artifacts_bucket

  provisioner "local-exec" {
    command = "aws s3api create-bucket --bucket ${local.artifacts_bucket} --region us-east-1 && aws s3api put-public-access-block --bucket ${local.artifacts_bucket} --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true && aws s3api put-bucket-tagging --bucket ${local.artifacts_bucket} --tagging TagSet=[{Key=projet,Value=fedmesh},{Key=domaine,Value=plateforme},{Key=proprietaire,Value=equipe-plateforme-fl}]"
  }

  provisioner "local-exec" {
    when    = destroy
    command = "aws s3 rb s3://${self.input} --force"
  }
}

resource "aws_s3_object" "etl_script" {
  bucket     = local.artifacts_bucket
  key        = "glue/etl.py"
  source     = "${path.module}/etl.py"
  etag       = filemd5("${path.module}/etl.py")
  depends_on = [terraform_data.artifacts]
}

resource "aws_s3_object" "csv" {
  for_each   = toset(local.domaines)
  bucket     = local.buckets["${each.key}-raw"].name
  key        = "etudiants/etudiants_${each.key}.csv"
  source     = local.csv_locaux[each.key]
  etag       = filemd5(local.csv_locaux[each.key])
  depends_on = [terraform_data.bucket]
}

resource "aws_glue_job" "etl" {
  for_each          = toset(local.domaines)
  name              = "job_${each.key}_etl_tf"
  description       = "ETL ${each.key} : controle qualite, curated Parquet, quarantine"
  role_arn          = local.lab_role
  glue_version      = "4.0"
  worker_type       = "G.1X"
  number_of_workers = 4

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${local.artifacts_bucket}/glue/etl.py"
  }

  default_arguments = {
    "--enable-auto-scaling" = "true"
    "--RAW"                 = "s3://${local.buckets["${each.key}-raw"].name}/etudiants/"
    "--CURATED"             = "s3://${local.buckets["${each.key}-curated"].name}/etudiants/"
    "--QUARANTINE"          = "s3://${local.buckets["${each.key}-quarantine"].name}/etudiants/"
  }

  tags = {
    domaine      = each.key
    proprietaire = "equipe-data-${each.key}"
  }
  depends_on = [aws_s3_object.etl_script]
}

resource "aws_glue_crawler" "curated" {
  for_each      = toset(local.domaines)
  name          = "crawler_${each.key}_curated_tf"
  description   = "Catalogue le Parquet curated du domaine ${each.key}"
  role          = local.lab_role
  database_name = aws_glue_catalog_database.db[each.key].name

  s3_target {
    path = "s3://${local.buckets["${each.key}-curated"].name}/etudiants/"
  }
  tags = {
    domaine      = each.key
    proprietaire = "equipe-data-${each.key}"
  }
  depends_on = [terraform_data.bucket]
}