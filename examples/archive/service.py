import os
import time
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


def local_client():
    client = boto3.client(
        "s3",
        endpoint_url=f"http://127.0.0.1:{int(os.environ['ARCHIVE_TEST_PORT'])}",
        region_name="us-east-1",
        aws_access_key_id=os.environ["RUSTFS_ACCESS_KEY"],
        aws_secret_access_key=os.environ["RUSTFS_SECRET_KEY"],
        config=Config(retries={"max_attempts": 0}, proxies={}),
    )
    for attempt in range(60):
        try:
            client.list_buckets()
            break
        except (EndpointConnectionError, ClientError, ConnectionError):
            if attempt == 59:
                raise
            time.sleep(0.5)
    return client
