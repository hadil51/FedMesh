import os
import boto3

sfn = boto3.client("stepfunctions")
glue = boto3.client("glue")


def demarrer(event, context):
    for rec in event["Records"]:
        sfn.start_execution(stateMachineArn=os.environ["STATE_MACHINE_ARN"], input=rec["body"])
    return {"ok": len(event["Records"])}


def catalogue(event, context):
    try:
        glue.start_crawler(Name=os.environ["CRAWLER"])
    except glue.exceptions.CrawlerRunningException:
        print("crawler deja en cours")
    return {"crawler": os.environ["CRAWLER"]}