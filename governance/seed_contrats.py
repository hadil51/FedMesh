"""Ecrit les contrats de donnees (1 par domaine) dans DynamoDB.
Usage : python seed_contrats.py"""
import boto3

REGION = "us-east-1"
SUFFIXE = "482915"
TABLE = "fedmesh_contrats_donnees"

COLONNES = [
    {"nom": "id_etudiant", "type": "string"},
    {"nom": "taux_presence", "type": "double"},
    {"nom": "moyenne", "type": "double"},
    {"nom": "heures_etude_semaine", "type": "double"},
    {"nom": "taux_devoirs_rendus", "type": "double"},
    {"nom": "echecs_precedents", "type": "bigint"},
    {"nom": "travaille_temps_partiel", "type": "bigint"},
    {"nom": "echec", "type": "bigint"},
]
REGLES = [
    'IsComplete "id_etudiant"',
    'IsUnique "id_etudiant"',
    'ColumnValues "taux_presence" between 0 and 1',
    'ColumnValues "moyenne" between 0 and 20',
    'ColumnValues "echec" in [0,1]',
]

table = boto3.resource("dynamodb", region_name=REGION).Table(TABLE)
for d in ["informatique", "gestion", "genie"]:
    table.put_item(Item={
        "produit": f"etudiants_{d}",
        "domaine": d,
        "proprietaire": f"equipe-data-{d}",
        "version": "1.0",
        "base_glue": f"fedmesh_{d}",
        "table_glue": f"etudiants_{d}",
        "emplacement": f"s3://fedmesh-{d}-curated-{SUFFIXE}/etudiants/",
        "format": "parquet",
        "cible": "echec",
        "colonnes": COLONNES,
        "regles_qualite": REGLES,
    })
    print("contrat ecrit :", f"etudiants_{d}")
