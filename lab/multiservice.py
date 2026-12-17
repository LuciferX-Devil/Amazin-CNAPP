import base64
import json
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from inspect import signature
from unittest.mock import patch

from botocore.stub import Stubber
from botocore.validate import validate_parameters


SCENARIOS = ("ex4-success", "ex4-empty", "ex4-s3-denied", "ex4-rds-denied")
BUCKETS = ("cnapp-ex4-versioned", "cnapp-ex4-unversioned", "cnapp-ex4-unreadable")
REGION = "us-east-1"
ACCOUNT = "123456789012"
S3_OPERATIONS = {"ListBuckets", "GetBucketVersioning", "GetPublicAccessBlock", "GetBucketLocation"}
RDS_OPERATIONS = {"DescribeDBInstances"}


def seed_multiservice(session, empty=False):
    manifest = {"buckets": [], "databases": [], "region": REGION, "account": ACCOUNT}
    if empty:
        return manifest
    s3, ec2, rds = (session.client(name) for name in ("s3", "ec2", "rds"))
    for name in BUCKETS:
        s3.create_bucket(Bucket=name)
    s3.put_bucket_versioning(Bucket=BUCKETS[0], VersioningConfiguration={"Status": "Enabled"})
    s3.put_public_access_block(Bucket=BUCKETS[0], PublicAccessBlockConfiguration={
        key: True for key in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
    })
    vpc = ec2.create_vpc(CidrBlock="10.54.0.0/16")["Vpc"]["VpcId"]
    subnets = [ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.54.{index}.0/24",
                               AvailabilityZone=f"us-east-1{zone}")["Subnet"]["SubnetId"]
               for index, zone in ((1, "a"), (2, "b"))]
    rds.create_db_subnet_group(DBSubnetGroupName="ex4-subnets", DBSubnetGroupDescription="Offline fixture",
                               SubnetIds=subnets)
    groups = []
    for secure in (True, False):
        name = "ex4-private" if secure else "ex4-public"
        group = ec2.create_security_group(GroupName=name, Description="Offline fixture", VpcId=vpc)["GroupId"]
        groups.append(group)
        rds.create_db_instance(DBInstanceIdentifier=name, DBInstanceClass="db.t3.micro",
                               Engine="postgres" if secure else "mysql", AllocatedStorage=20,
                               MasterUsername="fictionaluser", MasterUserPassword="DummyFixtureOnly123!",
                               PubliclyAccessible=not secure, StorageEncrypted=secure,
                               BackupRetentionPeriod=7 if secure else 0, DBSubnetGroupName="ex4-subnets",
                               VpcSecurityGroupIds=[group])
    manifest.update(buckets=list(BUCKETS), databases=["ex4-private", "ex4-public"], vpc=vpc,
                    subnets=subnets, security_groups=groups)
    return manifest


def bucket_page(params, empty=False):
    prefix = params.get("Prefix", "")
    region = params.get("BucketRegion", REGION)
    if region != REGION:
        raise ValueError("Exercise 4 BucketRegion supports us-east-1 only")
    names = [] if empty else [name for name in BUCKETS if name.startswith(prefix)]
    token = params.get("ContinuationToken")
    offset = 0
    if token is not None:
        try:
            decoded = json.loads(base64.urlsafe_b64decode(token.encode()).decode())
            offset = decoded["offset"]
            if decoded["prefix"] != prefix or decoded["region"] != region:
                raise ValueError("Continuation token scope changed")
            if type(offset) is not int or not 0 < offset < len(names):
                raise ValueError("Invalid continuation offset")
        except Exception as error:
            raise ValueError("Invalid local S3 continuation token") from error
    end = offset + params.get("MaxBuckets", 10000)
    response = {"Buckets": [{"Name": name, "CreationDate": datetime(2026, 12, 1, tzinfo=timezone.utc)}
                            for name in names[offset:end]],
                "Owner": {"ID": "0" * 64},
                "ResponseMetadata": {"HTTPStatusCode": 200, "RequestId": "ex4-list-buckets"}}
    if "Prefix" in params:
        response["Prefix"] = prefix
    if end < len(names):
        response["ContinuationToken"] = base64.urlsafe_b64encode(json.dumps(
            {"offset": end, "prefix": prefix, "region": region}).encode()).decode()
    return response


@contextmanager
def multiservice_scenario(session, scenario):
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown multiservice scenario: {scenario}")
    manifest = seed_multiservice(session, empty=scenario == "ex4-empty")
    original_client = session.client
    client_signature = signature(original_client)
    with ExitStack() as stack:
        def client(service_name, *args, **kwargs):
            arguments = client_signature.bind(service_name, *args, **kwargs).arguments
            if service_name not in ("s3", "rds"):
                raise ValueError("Exercise 4 supports injected S3 and RDS clients only")
            if arguments.get("endpoint_url") is not None:
                raise ValueError("Exercise 4 does not allow custom endpoints")
            if arguments.get("region_name") not in (None, REGION):
                raise ValueError("Exercise 4 client scope is us-east-1 only")
            for key in ("aws_access_key_id", "aws_secret_access_key", "aws_session_token"):
                if arguments.get(key) not in (None, "testing"):
                    raise ValueError("Exercise 4 accepts only lab dummy credentials")
            aws = original_client(service_name, *args, **kwargs)
            stack.callback(aws.close)
            if aws.meta.region_name != REGION:
                raise ValueError("Exercise 4 client scope is us-east-1 only")
            original_call = aws._make_api_call
            def api_call(operation_name, api_params):
                allowed = S3_OPERATIONS if service_name == "s3" else RDS_OPERATIONS
                if operation_name not in allowed:
                    raise ValueError(f"Exercise 4 does not expose {operation_name}")
                model = aws.meta.service_model.operation_model(operation_name)
                validate_parameters(api_params, model.input_shape)
                denied = ((scenario == "ex4-s3-denied" and operation_name == "ListBuckets") or
                          (scenario == "ex4-rds-denied" and service_name == "rds") or
                          (operation_name in ("GetBucketVersioning", "GetPublicAccessBlock") and
                           api_params.get("Bucket") == BUCKETS[2] and scenario != "ex4-empty"))
                if denied:
                    method = next(key for key, value in aws.meta.method_to_api_mapping.items()
                                  if value == operation_name)
                    with Stubber(aws) as stub:
                        stub.add_client_error(method,
                                              service_error_code="AccessDenied", http_status_code=403,
                                              service_message="Metadata access denied by local Exercise 4 fixture.",
                                              expected_params=deepcopy(api_params),
                                              response_meta={"RequestId": f"ex4-{operation_name}-denied"})
                        return original_call(operation_name, api_params)
                if operation_name == "ListBuckets":
                    response = bucket_page(api_params, empty=scenario == "ex4-empty")
                    with Stubber(aws) as stub:
                        stub.add_response("list_buckets", response, deepcopy(api_params))
                        return original_call(operation_name, api_params)
                response = original_call(operation_name, api_params)
                body = {key: value for key, value in response.items() if key != "ResponseMetadata"}
                if operation_name == "GetBucketLocation" and body.get("LocationConstraint") is None:
                    body.pop("LocationConstraint", None)
                validate_parameters(body, model.output_shape)
                return response
            stack.enter_context(patch.object(aws, "_make_api_call", side_effect=api_call))
            return aws
        stack.enter_context(patch.object(session, "client", side_effect=client))
        manifest.update(scenario=scenario, backend="Moto metadata; Stubber S3 discovery and selected denials",
                        expected_discovered={"s3": None if scenario == "ex4-s3-denied" else len(manifest["buckets"]),
                                             "rds": None if scenario == "ex4-rds-denied" else len(manifest["databases"])})
        yield manifest
