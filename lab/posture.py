import base64
import json
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from inspect import signature
from unittest.mock import patch

from botocore.stub import Stubber
from botocore.validate import validate_parameters


SCENARIOS = ("ex5-secure", "ex5-violating", "ex5-mixed", "ex5-denied",
             "ex5-missing", "ex5-empty", "ex5-service-denied")
REGION = "us-east-1"
PROFILES = {"ex5-secure": ("restricted",), "ex5-violating": ("open", "intermediate"),
            "ex5-mixed": ("restricted", "open", "intermediate"), "ex5-denied": ("restricted",),
            "ex5-missing": ("restricted",), "ex5-empty": (), "ex5-service-denied": ("restricted",)}
OPERATIONS = {"ec2": {"DescribeInstances", "DescribeVolumes", "DescribeSecurityGroups"},
              "s3": {"ListBuckets", "GetBucketVersioning", "GetPublicAccessBlock"},
              "rds": {"DescribeDBInstances"}}


def ingress(profile):
    if profile == "restricted":
        return [{"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443,
                 "IpRanges": [{"CidrIp": "10.55.0.0/16"}], "Ipv6Ranges": [{"CidrIpv6": "2001:db8:55::/64"}]}]
    if profile == "open":
        return [{"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22,
                 "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
                {"IpProtocol": "tcp", "FromPort": 3389, "ToPort": 3389,
                 "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
                {"IpProtocol": "-1", "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}]
    return [{"IpProtocol": "tcp", "FromPort": 20, "ToPort": 3390,
             "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
            {"IpProtocol": "tcp", "FromPort": 3380, "ToPort": 3390,
             "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}]


def seed_posture(session, scenario):
    profiles = PROFILES[scenario]
    manifest = {"scenario": scenario, "account": "123456789012", "region": REGION, "resources": {}}
    if not profiles:
        return manifest
    ec2, s3, rds = (session.client(name) for name in ("ec2", "s3", "rds"))
    vpc = ec2.create_vpc(CidrBlock="10.55.0.0/16")["Vpc"]["VpcId"]
    subnets = [ec2.create_subnet(VpcId=vpc, CidrBlock=f"10.55.{i}.0/24",
                               AvailabilityZone=f"us-east-1{zone}")["Subnet"]["SubnetId"]
               for i, zone in ((1, "a"), (2, "b"))]
    rds.create_db_subnet_group(DBSubnetGroupName="ex5-subnets", DBSubnetGroupDescription="Offline fixture",
                               SubnetIds=subnets)
    tags = [{"Key": "Exercise", "Value": "5"}]
    for profile in profiles:
        restricted = profile == "restricted"
        group = ec2.create_security_group(GroupName=f"ex5-{profile}", Description="Offline evidence",
                                           VpcId=vpc, TagSpecifications=[{"ResourceType": "security-group", "Tags": tags}])["GroupId"]
        ec2.authorize_security_group_ingress(GroupId=group, IpPermissions=ingress(profile))
        instance = ec2.run_instances(ImageId="ami-0123456789abcdef0", InstanceType="t3.micro",
            MinCount=1, MaxCount=1, SubnetId=subnets[0], SecurityGroupIds=[group],
            MetadataOptions={"HttpTokens": "required" if restricted else "optional"},
            BlockDeviceMappings=[{"DeviceName": "/dev/sda1", "Ebs": {"VolumeSize": 8, "Encrypted": restricted}}],
            TagSpecifications=[{"ResourceType": "instance", "Tags": tags + [{"Key": "Name", "Value": f"ex5-{profile}"}]}])["Instances"][0]
        volume = instance["BlockDeviceMappings"][0]["Ebs"]["VolumeId"]
        ec2.create_tags(Resources=[volume], Tags=tags)
        bucket = f"cnapp-ex5-{profile}"
        s3.create_bucket(Bucket=bucket)
        if profile != "open":
            s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
            if profile == "intermediate":
                s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Suspended"})
            s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
                "BlockPublicAcls": True, "IgnorePublicAcls": restricted,
                "BlockPublicPolicy": restricted, "RestrictPublicBuckets": True})
        database = f"ex5-{profile}"
        rds.create_db_instance(DBInstanceIdentifier=database, DBInstanceClass="db.t3.micro", Engine="postgres",
            AllocatedStorage=20, MasterUsername="fictionaluser", MasterUserPassword="DummyFixtureOnly123!",
            StorageEncrypted=restricted, PubliclyAccessible=not restricted,
            BackupRetentionPeriod={"restricted": 7, "open": 0, "intermediate": 3}[profile],
            DBSubnetGroupName="ex5-subnets", VpcSecurityGroupIds=[group])
        manifest["resources"][profile] = {"instance": instance["InstanceId"], "volume": volume,
                                           "security_group": group, "bucket": bucket, "database": database}
    manifest.update(vpc=vpc, subnets=subnets)
    return manifest


def list_bucket_page(response, params, scenario):
    if params.get("BucketRegion", REGION) != REGION:
        raise ValueError("Exercise 5 BucketRegion supports us-east-1 only")
    prefix = params.get("Prefix", "")
    rows = [row for row in response["Buckets"] if row["Name"].startswith(prefix)]
    offset = 0
    if "ContinuationToken" in params:
        try:
            token = json.loads(base64.urlsafe_b64decode(params["ContinuationToken"].encode()))
            offset = token["offset"]
            if token["prefix"] != prefix or token["scenario"] != scenario or type(offset) is not int or not 0 < offset < len(rows):
                raise ValueError("Token scope mismatch")
        except Exception as error:
            raise ValueError("Invalid local Exercise 5 continuation token") from error
    end = offset + params.get("MaxBuckets", 10000)
    result = {"Buckets": deepcopy(rows[offset:end]), "Owner": deepcopy(response["Owner"])}
    if "Prefix" in params:
        result["Prefix"] = prefix
    if end < len(rows):
        result["ContinuationToken"] = base64.urlsafe_b64encode(json.dumps(
            {"offset": end, "prefix": prefix, "scenario": scenario}).encode()).decode()
    return result


def omit_evidence(operation, response):
    if operation == "DescribeInstances":
        for reservation in response["Reservations"]:
            for instance in reservation["Instances"]:
                instance.pop("MetadataOptions", None)
    elif operation == "DescribeVolumes":
        for volume in response["Volumes"]:
            volume.pop("Encrypted", None)
    elif operation == "DescribeSecurityGroups":
        for group in response["SecurityGroups"]:
            group.pop("IpPermissions", None)
    elif operation == "GetPublicAccessBlock":
        response.pop("PublicAccessBlockConfiguration", None)
    elif operation == "DescribeDBInstances":
        for database in response["DBInstances"]:
            for key in ("StorageEncrypted", "PubliclyAccessible", "BackupRetentionPeriod"):
                database.pop(key, None)
    return response


@contextmanager
def posture_scenario(session, scenario):
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown posture scenario: {scenario}")
    manifest = seed_posture(session, scenario)
    original_client = session.client
    client_signature = signature(original_client)
    with ExitStack() as stack:
        def client(service_name, *args, **kwargs):
            arguments = client_signature.bind(service_name, *args, **kwargs).arguments
            if service_name not in OPERATIONS:
                raise ValueError("Exercise 5 supports EC2/S3/RDS clients only")
            if arguments.get("endpoint_url") is not None or arguments.get("region_name") not in (None, REGION):
                raise ValueError("Exercise 5 requires standard local-mocked endpoints and us-east-1")
            for key in ("aws_access_key_id", "aws_secret_access_key", "aws_session_token"):
                if arguments.get(key) not in (None, "testing"):
                    raise ValueError("Exercise 5 accepts only dummy credentials")
            aws = original_client(service_name, *args, **kwargs)
            stack.callback(aws.close)
            if aws.meta.region_name != REGION:
                raise ValueError("Exercise 5 scope is us-east-1 only")
            original_call = aws._make_api_call
            def api_call(operation, params):
                if operation not in OPERATIONS[service_name]:
                    raise ValueError(f"Exercise 5 does not expose {operation}")
                model = aws.meta.service_model.operation_model(operation)
                validate_parameters(params, model.input_shape)
                method = next(key for key, value in aws.meta.method_to_api_mapping.items() if value == operation)
                denied = ((scenario == "ex5-service-denied" and operation == "DescribeDBInstances") or
                          (scenario == "ex5-denied" and operation in ("GetBucketVersioning", "GetPublicAccessBlock")))
                if denied:
                    with Stubber(aws) as stub:
                        stub.add_client_error(method, service_error_code="AccessDenied", http_status_code=403,
                            service_message="Inspection denied by local Exercise 5 fixture.", expected_params=deepcopy(params),
                            response_meta={"RequestId": f"ex5-{operation}-denied"})
                        return original_call(operation, params)
                forwarded = deepcopy(params)
                if service_name == "ec2":
                    forwarded.setdefault("Filters", []).append({"Name": "tag:Exercise", "Values": ["5"]})
                response = original_call(operation, {} if operation == "ListBuckets" else forwarded)
                if operation == "ListBuckets":
                    response = list_bucket_page(response, params, scenario)
                if scenario == "ex5-missing":
                    response = omit_evidence(operation, deepcopy(response))
                body = {key: value for key, value in response.items() if key != "ResponseMetadata"}
                validate_parameters(body, model.output_shape)
                if operation == "ListBuckets" or scenario == "ex5-missing":
                    body["ResponseMetadata"] = deepcopy(response.get("ResponseMetadata", {
                        "HTTPStatusCode": 200, "RequestId": f"ex5-{operation}-success"}))
                    with Stubber(aws) as stub:
                        stub.add_response(method, body, deepcopy(params))
                        return original_call(operation, params)
                return response
            stack.enter_context(patch.object(aws, "_make_api_call", side_effect=api_call))
            return aws
        stack.enter_context(patch.object(session, "client", side_effect=client))
        n = len(PROFILES[scenario])
        manifest["seeded_counts"] = {key: n for key in ("instances", "volumes", "security_groups", "buckets", "databases")}
        manifest["backend"] = "Moto; Stubber S3 paging, denials and optional-field omission variants"
        yield manifest
