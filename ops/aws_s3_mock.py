"""No ambient credentials or real endpoints in the S3 trial."""
from contextlib import contextmanager, closing
from unittest.mock import patch
from uuid import uuid4

import boto3
from botocore.config import Config
from moto import mock_aws


@contextmanager
def bucket():
    region = "ap-northeast-1"
    name = "dg-trial-"+uuid4().hex
    with mock_aws(), patch("botocore.httpsession.URLLib3Session.send",side_effect=AssertionError("Offline only")):
        with closing(boto3.client("s3", region_name=region, aws_access_key_id="synthetic",
                          aws_secret_access_key="synthetic", endpoint_url="https://s3.ap-northeast-1.amazonaws.com",
                          config=Config(retries={"total_max_attempts":1}))) as client:
            client.create_bucket(Bucket=name,CreateBucketConfiguration={"LocationConstraint":region})
            yield client,name
            client.delete_bucket(Bucket=name)
