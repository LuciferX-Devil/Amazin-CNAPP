import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from botocore.exceptions import ClientError, ParamValidationError
from botocore.httpsession import URLLib3Session
from lab.__main__ import select_scenario
from lab.posture import SCENARIOS, PROFILES, posture_scenario, ingress


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_posture_inventory_and_paginators(local_only, scenario):
    with posture_scenario(local_only, scenario) as manifest:
        count = len(PROFILES[scenario])
        for service, operation, key, size in (
            ("ec2", "describe_instances", "Reservations", 5),
            ("ec2", "describe_volumes", "Volumes", 5),
            ("ec2", "describe_security_groups", "SecurityGroups", 5),
            ("s3", "list_buckets", "Buckets", 1),
            ("rds", "describe_db_instances", "DBInstances", 20),
        ):
            aws = local_only.client(service)
            if scenario == "ex5-service-denied" and service == "rds":
                with pytest.raises(ClientError) as error:
                    list(aws.get_paginator(operation).paginate(PaginationConfig={"PageSize": size}))
                assert error.value.response["Error"]["Code"] == "AccessDenied"
                assert error.value.operation_name == "DescribeDBInstances"
                assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 403
                continue
            pages = list(aws.get_paginator(operation).paginate(PaginationConfig={"PageSize": size}))
            assert sum(len(page[key]) for page in pages) == count
            assert len(pages) == (max(1, count) if service == "s3" else 1)
            if operation == "describe_instances":
                assert sum(len(r["Instances"]) for page in pages for r in page[key]) == count
        assert set(manifest["seeded_counts"].values()) == {count}


def test_exact_configurations_and_relationships(local_only):
    with posture_scenario(local_only, "ex5-mixed") as manifest:
        ec2, s3, rds = (local_only.client(service) for service in ("ec2", "s3", "rds"))
        instances = {i["InstanceId"]: i for r in ec2.describe_instances()["Reservations"] for i in r["Instances"]}
        volumes = {v["VolumeId"]: v for v in ec2.describe_volumes()["Volumes"]}
        groups = {g["GroupId"]: g for g in ec2.describe_security_groups()["SecurityGroups"]}
        databases = {d["DBInstanceIdentifier"]: d for d in rds.describe_db_instances()["DBInstances"]}
        for profile, ids in manifest["resources"].items():
            restricted = profile == "restricted"
            instance, volume, group = instances[ids["instance"]], volumes[ids["volume"]], groups[ids["security_group"]]
            assert instance["MetadataOptions"]["HttpTokens"] == ("required" if restricted else "optional")
            assert instance["BlockDeviceMappings"][0]["Ebs"]["VolumeId"] == ids["volume"]
            assert instance["SecurityGroups"][0]["GroupId"] == ids["security_group"]
            assert volume["Encrypted"] is restricted
            assert volume["Attachments"][0]["InstanceId"] == ids["instance"]
            actual = [{k: v for k, v in permission.items() if k in ("IpProtocol", "FromPort", "ToPort", "IpRanges", "Ipv6Ranges") and v != []}
                      for permission in group["IpPermissions"]]
            assert actual == ingress(profile)
            version = s3.get_bucket_versioning(Bucket=ids["bucket"])
            if profile == "open":
                assert "Status" not in version
                with pytest.raises(ClientError) as error:
                    s3.get_public_access_block(Bucket=ids["bucket"])
                assert error.value.response["Error"]["Code"] == "NoSuchPublicAccessBlockConfiguration"
                assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
            else:
                assert version["Status"] == ("Enabled" if restricted else "Suspended")
                block = s3.get_public_access_block(Bucket=ids["bucket"])["PublicAccessBlockConfiguration"]
                assert block == {"BlockPublicAcls": True, "IgnorePublicAcls": restricted,
                                 "BlockPublicPolicy": restricted, "RestrictPublicBuckets": True}
            database = databases[ids["database"]]
            assert database["StorageEncrypted"] is restricted
            assert database["PubliclyAccessible"] is not restricted
            assert database["BackupRetentionPeriod"] == {"restricted": 7, "open": 0, "intermediate": 3}[profile]
            assert database["DBSubnetGroup"]["VpcId"] == manifest["vpc"]
            assert database["VpcSecurityGroups"][0]["VpcSecurityGroupId"] == ids["security_group"]


def test_missing_fields_are_successful_and_model_valid(local_only):
    with posture_scenario(local_only, "ex5-missing") as manifest:
        ec2, s3, rds = (local_only.client(service) for service in ("ec2", "s3", "rds"))
        assert "MetadataOptions" not in ec2.describe_instances()["Reservations"][0]["Instances"][0]
        assert "Encrypted" not in ec2.describe_volumes()["Volumes"][0]
        assert "IpPermissions" not in ec2.describe_security_groups()["SecurityGroups"][0]
        for response in (ec2.describe_volumes(), rds.describe_db_instances()):
            assert response["ResponseMetadata"]["HTTPStatusCode"] == 200
        database = rds.describe_db_instances()["DBInstances"][0]
        assert not {"StorageEncrypted", "PubliclyAccessible", "BackupRetentionPeriod"} & database.keys()
        bucket = manifest["resources"]["restricted"]["bucket"]
        block = s3.get_public_access_block(Bucket=bucket)
        assert block["ResponseMetadata"]["HTTPStatusCode"] == 200
        assert "PublicAccessBlockConfiguration" not in block
        assert s3.get_bucket_versioning(Bucket=bucket)["Status"] == "Enabled"


def test_denied_enrichment_does_not_disable_discovery(local_only):
    with posture_scenario(local_only, "ex5-denied") as manifest:
        s3 = local_only.client("s3")
        name = manifest["resources"]["restricted"]["bucket"]
        for method in ("get_bucket_versioning", "get_public_access_block"):
            for _ in range(2):
                with pytest.raises(ClientError) as error:
                    getattr(s3, method)(Bucket=name)
                assert error.value.response["Error"]["Code"] == "AccessDenied"
                assert error.value.response["Error"]["Message"]
                assert error.value.response["ResponseMetadata"]["RequestId"]
                assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 403
                assert len(s3.list_buckets()["Buckets"]) == 1
        assert len(local_only.client("rds").describe_db_instances()["DBInstances"]) == 1


def test_discovery_failure_isolation(local_only):
    with posture_scenario(local_only, "ex5-service-denied"):
        for _ in range(2):
            with pytest.raises(ClientError):
                local_only.client("rds").describe_db_instances()
            assert len(local_only.client("s3").list_buckets()["Buckets"]) == 1
            assert len(local_only.client("ec2").describe_volumes()["Volumes"]) == 1


def test_paging_filtering_and_resumption(local_only):
    with posture_scenario(local_only, "ex5-mixed") as manifest:
        s3 = local_only.client("s3")
        pages = list(s3.get_paginator("list_buckets").paginate(PaginationConfig={"PageSize": 2}))
        assert [len(p["Buckets"]) for p in pages] == [2, 1]
        names = [b["Name"] for p in pages for b in p["Buckets"]]
        assert len(set(names)) == 3
        assert not pages[-1].get("ContinuationToken")
        last = s3.list_buckets(MaxBuckets=2, ContinuationToken=pages[0]["ContinuationToken"])
        assert len(last["Buckets"]) == 1
        iterator = s3.get_paginator("list_buckets").paginate(PaginationConfig={"PageSize": 2, "MaxItems": 1})
        first = [b for p in iterator for b in p["Buckets"]]
        rest = [b for p in s3.get_paginator("list_buckets").paginate(
            PaginationConfig={"PageSize": 2, "StartingToken": iterator.resume_token}) for b in p["Buckets"]]
        assert [b["Name"] for b in first + rest] == names
        assert len(s3.list_buckets(Prefix="cnapp-ex5-restricted", BucketRegion="us-east-1")["Buckets"]) == 1
        assert s3.list_buckets(Prefix="no-match")["Buckets"] == []
        ec2 = local_only.client("ec2")
        ids = manifest["resources"]["open"]
        assert len(ec2.describe_instances(InstanceIds=[ids["instance"]])["Reservations"]) == 1
        assert len(ec2.describe_volumes(Filters=[{"Name": "encrypted", "Values": ["false"]}])["Volumes"]) == 2
        assert len(ec2.describe_security_groups(GroupIds=[ids["security_group"]])["SecurityGroups"]) == 1
        rds = local_only.client("rds")
        assert len(rds.describe_db_instances(DBInstanceIdentifier=ids["database"])["DBInstances"]) == 1
        iterator = rds.get_paginator("describe_db_instances").paginate(PaginationConfig={"PageSize": 20, "MaxItems": 1})
        first = [d for p in iterator for d in p["DBInstances"]]
        rest = [d for p in rds.get_paginator("describe_db_instances").paginate(
            PaginationConfig={"PageSize": 20, "StartingToken": iterator.resume_token}) for d in p["DBInstances"]]
        assert len({d["DBInstanceIdentifier"] for d in first + rest}) == 3


def test_guards_and_read_only_operations(local_only):
    with posture_scenario(local_only, "ex5-mixed"):
        assert local_only.get_credentials().access_key == "testing"
        assert os.environ["AWS_SHARED_CREDENTIALS_FILE"] == os.devnull
        assert os.environ["AWS_CONFIG_FILE"] == os.devnull
        assert os.environ["AWS_EC2_METADATA_DISABLED"] == "true"
        for service in ("ec2", "s3", "rds"):
            for kwargs in ({"endpoint_url": "https://example.com"}, {"region_name": "us-west-2"},
                           {"aws_secret_access_key": "not-lab"}):
                with pytest.raises(ValueError):
                    local_only.client(service, **kwargs)
        with pytest.raises(ValueError):
            local_only.client("s3").get_object(Bucket="example", Key="no")
        with pytest.raises(ValueError):
            local_only.client("ec2").create_vpc(CidrBlock="10.1.0.0/16")
        with pytest.raises(ValueError):
            local_only.client("iam")
        with pytest.raises(ParamValidationError):
            local_only.client("s3").list_buckets(MaxBuckets=0)
        with pytest.raises(RuntimeError, match="outbound"):
            socket.create_connection(("example.com", 443))
        with pytest.raises(RuntimeError, match="outbound"):
            socket.getaddrinfo("example.com", 443)
        with pytest.raises(RuntimeError, match="outbound"):
            URLLib3Session().send(None)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_runner_injection(scenario, tmp_path):
    assert select_scenario("exercise05.py") == "ex5-mixed"
    assert select_scenario("exercise05.py", "baseline") == "baseline"
    probe = tmp_path / "exercise05.py"
    probe.write_text(f'assert resources["scenario"] == "{scenario}"\n'
                     'assert session.get_credentials().access_key == "testing"\n'
                     'assert session.client("ec2").can_paginate("describe_volumes")\n')
    result = subprocess.run([sys.executable, "-m", "lab", "--scenario", scenario, str(probe)],
                            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
