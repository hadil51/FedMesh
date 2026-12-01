import sys
from awsglue.utils import getResolvedOptions
from pyspark.context import SparkContext
from awsglue.context import GlueContext
from awsglue.job import Job
from pyspark.sql import functions as F

args = getResolvedOptions(sys.argv, ["JOB_NAME", "RAW", "CURATED", "QUARANTINE"])
sc = SparkContext()
glue = GlueContext(sc)
spark = glue.spark_session
job = Job(glue)
job.init(args["JOB_NAME"], args)

df = spark.read.option("header", "true").option("inferSchema", "true").csv(args["RAW"])

regles = (
    F.col("id_etudiant").isNotNull()
    & F.col("taux_presence").between(0, 1)
    & F.col("moyenne").between(0, 20)
    & F.col("taux_devoirs_rendus").between(0, 1)
    & F.col("echec").isin(0, 1)
    & (F.col("echecs_precedents") >= 0)
)
doublons = (df.groupBy("id_etudiant").count().filter("count > 1")
              .select("id_etudiant").withColumn("_dup", F.lit(True)))

d = df.join(doublons, "id_etudiant", "left").withColumn(
    "_ok", F.coalesce(regles, F.lit(False)) & F.col("_dup").isNull())

bon = d.filter(F.col("_ok")).drop("_dup", "_ok")
mauvais = d.filter(~F.col("_ok")).drop("_dup", "_ok")

nb_bon, nb_mauvais = bon.count(), mauvais.count()
print("valides:", nb_bon, "quarantaine:", nb_mauvais)

bon.write.mode("overwrite").parquet(args["CURATED"])
import boto3
from urllib.parse import urlparse
u = urlparse(args["QUARANTINE"])
boto3.resource("s3").Bucket(u.netloc).objects.filter(Prefix=u.path.lstrip("/")).delete()
if nb_mauvais > 0:
    mauvais.write.mode("overwrite").parquet(args["QUARANTINE"])

job.commit()