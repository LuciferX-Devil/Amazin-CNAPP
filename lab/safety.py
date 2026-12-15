import os
import socket
from contextlib import contextmanager, ExitStack
from unittest.mock import patch
import boto3
from botocore.httpsession import URLLib3Session
from moto import mock_aws

def blocked(*args, **kwargs):
    raise RuntimeError("Local lab: outbound network access is disabled")

@contextmanager
def offline_lab():

    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_") and not k.startswith("MOTO_")}
    env.update(AWS_ACCESS_KEY_ID="testing", AWS_SECRET_ACCESS_KEY="testing",
               AWS_SESSION_TOKEN="testing", AWS_DEFAULT_REGION="us-east-1",
               AWS_EC2_METADATA_DISABLED="true", AWS_CONFIG_FILE=os.devnull,
               AWS_SHARED_CREDENTIALS_FILE=os.devnull)
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        stack.enter_context(patch.object(boto3, "DEFAULT_SESSION", None))
        stack.enter_context(patch.object(URLLib3Session, "send", blocked))
        stack.enter_context(patch.object(socket.socket, "connect", blocked))
        stack.enter_context(patch.object(socket.socket, "connect_ex", blocked))
        stack.enter_context(patch.object(socket, "create_connection", blocked))
        stack.enter_context(patch.object(socket, "getaddrinfo", blocked))
        stack.enter_context(mock_aws())
        yield boto3.Session(region_name="us-east-1", aws_access_key_id="testing",
                            aws_secret_access_key="testing", aws_session_token="testing")
