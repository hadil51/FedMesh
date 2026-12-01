locals {
  domaines = ["informatique", "gestion", "genie"]
  zones    = ["raw", "curated", "quarantine"]

  buckets = {
    for p in setproduct(local.domaines, local.zones) :
    "${p[0]}-${p[1]}" => {
      domaine = p[0]
      name    = "fedmesh-${p[0]}-${p[1]}-tf-482915"
    }
  }
}

resource "terraform_data" "bucket" {
  for_each = local.buckets
  input = {
    name    = each.value.name
    domaine = each.value.domaine
  }

  provisioner "local-exec" {
    command = "aws s3api create-bucket --bucket ${each.value.name} --region us-east-1 && aws s3api put-public-access-block --bucket ${each.value.name} --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true && aws s3api put-bucket-encryption --bucket ${each.value.name} --server-side-encryption-configuration Rules=[{ApplyServerSideEncryptionByDefault={SSEAlgorithm=AES256}}] && aws s3api put-bucket-tagging --bucket ${each.value.name} --tagging TagSet=[{Key=projet,Value=fedmesh},{Key=domaine,Value=${each.value.domaine}},{Key=proprietaire,Value=equipe-data-${each.value.domaine}}]"
  }

  provisioner "local-exec" {
    when    = destroy
    command = "aws s3 rb s3://${self.input.name} --force"
  }
}

resource "aws_glue_catalog_database" "db" {
  for_each    = toset(local.domaines)
  name        = "fedmesh_${each.key}_tf"
  description = "Base de donnees du domaine ${each.key} (Terraform)"
}

resource "aws_athena_workgroup" "wg" {
  for_each      = toset(local.domaines)
  name          = "wg_${each.key}_tf"
  description   = "Workgroup du domaine ${each.key} (Terraform)"
  force_destroy = true
  tags = {
    domaine      = each.key
    proprietaire = "equipe-data-${each.key}"
  }
  configuration {
    result_configuration {
      output_location = "s3://${local.buckets["${each.key}-curated"].name}/athena-results/"
    }
  }
  depends_on = [terraform_data.bucket]
}