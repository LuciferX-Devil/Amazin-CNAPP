import os
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from botocore.exceptions import ClientError, ParamValidationError
from botocore.httpsession import URLLib3Session
from lab.__main__ import select_scenario
from lab.multiservice import BUCKETS, SCENARIOS, multiservice_scenario


@pytest.mark.parametrize("scenario,s3_count,rds_count", [
    ("ex4-success", 3, 2), ("ex4-empty", 0, 0),
    ("ex4-s3-denied", None, 2), ("ex4-rds-denied", 3, None),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_discovery_and_independent_services(local_only, scenario, s3_count, rds_count, reverse):
    with multiservice_scenario(local_only, scenario) as manifest:
        services = [("s3", "list_buckets", "Buckets", s3_count),
                    ("rds", "describe_db_instances", "DBInstances", rds_count)]
        for service, operation, key, expected in reversed(services) if reverse else services:
            aws = local_only.client(service)
            if expected is None:
                for _ in range(2):
                    with pytest.raises(ClientError) as error:
                        list(aws.get_paginator(operation).paginate())
                    assert error.value.response["Error"]["Code"] == "AccessDenied"
                    assert error.value.response["Error"]["Message"]
                    assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 403
                    assert error.value.response["ResponseMetadata"]["RequestId"]
                    assert error.value.operation_name == aws.meta.method_to_api_mapping[operation]
            else:
                pages = list(aws.get_paginator(operation).paginate())
                assert len(pages) == 1
                assert sum(len(page[key]) for page in pages) == expected
        assert manifest["expected_discovered"] == {"s3": s3_count, "rds": rds_count}


def test_s3_enrichment_contrasts_and_recovery(local_only):
    with multiservice_scenario(local_only, "ex4-success"):
        aws = local_only.client("s3")
        buckets = aws.list_buckets()["Buckets"]
        assert {row["Name"] for row in buckets} == set(BUCKETS)
        assert all(row["CreationDate"] == datetime.fromisoformat("2026-12-01T00:00:00+00:00") for row in buckets)
        for operation in ("get_bucket_versioning", "get_public_access_block"):
            with pytest.raises(ClientError) as error:
                getattr(aws, operation)(Bucket=BUCKETS[2])
            assert error.value.response["Error"]["Code"] == "AccessDenied"
            assert len(aws.list_buckets()["Buckets"]) == 3
        assert aws.get_bucket_versioning(Bucket=BUCKETS[0])["Status"] == "Enabled"
        assert "Status" not in aws.get_bucket_versioning(Bucket=BUCKETS[1])
        assert all(aws.get_public_access_block(Bucket=BUCKETS[0])["PublicAccessBlockConfiguration"].values())
        with pytest.raises(ClientError) as missing:
            aws.get_public_access_block(Bucket=BUCKETS[1])
        assert missing.value.response["Error"]["Code"] == "NoSuchPublicAccessBlockConfiguration"
        assert missing.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
        assert aws.get_bucket_location(Bucket=BUCKETS[0])["LocationConstraint"] is None
        assert len(local_only.client("rds").describe_db_instances()["DBInstances"]) == 2


def test_rds_metadata_and_parameters(local_only):
    with multiservice_scenario(local_only, "ex4-success") as manifest:
        aws = local_only.client("rds")
        rows = aws.describe_db_instances()["DBInstances"]
        assert len(rows) == 2
        for row in rows:
            secure = row["DBInstanceIdentifier"] == "ex4-private"
            assert row["Engine"] == ("postgres" if secure else "mysql")
            assert row["DBInstanceStatus"] == "available"
            assert row["PubliclyAccessible"] is not secure
            assert row["StorageEncrypted"] is secure
            assert row["BackupRetentionPeriod"] == (7 if secure else 0)
            assert row["DBSubnetGroup"]["VpcId"] == manifest["vpc"]
            assert row["VpcSecurityGroups"][0]["VpcSecurityGroupId"] in manifest["security_groups"]
        assert len(aws.describe_db_instances(DBInstanceIdentifier="ex4-private")["DBInstances"]) == 1
        filtered = aws.describe_db_instances(Filters=[{"Name": "engine", "Values": ["postgres"]}])
        assert [row["DBInstanceIdentifier"] for row in filtered["DBInstances"]] == ["ex4-private"]
        for size in (20, 100):
            pages = list(aws.get_paginator("describe_db_instances").paginate(PaginationConfig={"PageSize": size}))
            assert len(pages) == 1 and len(pages[0]["DBInstances"]) == 2
            assert not pages[0].get("Marker")
        first = aws.get_paginator("describe_db_instances").paginate(PaginationConfig={"PageSize": 20, "MaxItems": 1})
        first_rows = list(first)[0]["DBInstances"]
        assert len(first_rows) == 1 and first.resume_token
        resumed = list(aws.get_paginator("describe_db_instances").paginate(
            PaginationConfig={"PageSize": 20, "StartingToken": first.resume_token}))[0]["DBInstances"]
        assert len(resumed) == 1
        assert {row["DBInstanceIdentifier"] for row in first_rows + resumed} == set(manifest["databases"])
        with pytest.raises(ParamValidationError):
            aws.describe_db_instances(MaxRecords="invalid")


@pytest.mark.parametrize("size,page_lengths", [(1, [1, 1, 1]), (2, [2, 1]), (10000, [3])])
def test_s3_real_sdk_pagination_over_stubber(local_only, size, page_lengths):
    with multiservice_scenario(local_only, "ex4-success"):
        aws = local_only.client("s3")
        pages = list(aws.get_paginator("list_buckets").paginate(PaginationConfig={"PageSize": size}))
        assert [len(page["Buckets"]) for page in pages] == page_lengths
        assert [row["Name"] for page in pages for row in page["Buckets"]] == list(BUCKETS)
        assert all(page.get("ContinuationToken") for page in pages[:-1])
        assert "ContinuationToken" not in pages[-1]
        assert len(local_only.client("s3").list_buckets()["Buckets"]) == 3


def test_s3_filters_manual_tokens_and_client_truncation(local_only):
    with multiservice_scenario(local_only, "ex4-success"):
        aws = local_only.client("s3")
        first = aws.list_buckets(MaxBuckets=2, Prefix="cnapp-ex4-", BucketRegion="us-east-1")
        last = aws.list_buckets(MaxBuckets=2, Prefix="cnapp-ex4-", BucketRegion="us-east-1",
                               ContinuationToken=first["ContinuationToken"])
        assert len(first["Buckets"]) == 2 and len(last["Buckets"]) == 1
        assert len(aws.list_buckets(Prefix=BUCKETS[0])["Buckets"]) == 1
        assert aws.list_buckets(Prefix="nonmatching")["Buckets"] == []
        iterator = aws.get_paginator("list_buckets").paginate(PaginationConfig={"PageSize": 2, "MaxItems": 1})
        rows = list(iterator)[0]["Buckets"]
        rest = list(aws.get_paginator("list_buckets").paginate(
            PaginationConfig={"PageSize": 2, "StartingToken": iterator.resume_token}))
        assert [r["Name"] for r in rows + [b for p in rest for b in p["Buckets"]]] == list(BUCKETS)
        with pytest.raises(ParamValidationError):
            aws.list_buckets(MaxBuckets=0)
        with pytest.raises(ValueError, match="continuation token"):
            aws.list_buckets(ContinuationToken="not-a-token")
        with pytest.raises(ValueError, match="BucketRegion"):
            aws.list_buckets(BucketRegion="us-west-2")


@pytest.mark.parametrize("service", ["s3", "rds"])
def test_scope_and_network_guards(local_only, service):
    with multiservice_scenario(local_only, "ex4-success"):
        assert local_only.get_credentials().access_key == "testing"
        assert os.environ["AWS_CONFIG_FILE"] == os.devnull
        assert os.environ["AWS_SHARED_CREDENTIALS_FILE"] == os.devnull
        assert os.environ["AWS_EC2_METADATA_DISABLED"] == "true"
        for kwargs in ({"endpoint_url": "https://example.com"}, {"region_name": "us-west-2"},
                       {"aws_access_key_id": "not-lab"}):
            with pytest.raises(ValueError):
                local_only.client(service, **kwargs)
        with pytest.raises(RuntimeError, match="outbound"):
            socket.create_connection(("example.com", 443))
        with pytest.raises(RuntimeError, match="outbound"):
            socket.getaddrinfo("example.com", 443)
        with pytest.raises(RuntimeError, match="outbound"):
            URLLib3Session().send(None)
        if service == "s3":
            with pytest.raises(ValueError, match="does not expose"):
                local_only.client(service).get_object(Bucket=BUCKETS[0], Key="anything")
        else:
            with pytest.raises(ValueError, match="does not expose"):
                local_only.client(service).describe_db_snapshots()
        with pytest.raises(ValueError, match="clients only"):
            local_only.client("ec2")


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_injected_context_and_cli(scenario, tmp_path):
    assert select_scenario("exercise04.py") == "ex4-success"
    assert select_scenario("exercise04.py", "baseline") == "baseline"
    root = Path(__file__).resolve().parents[1]
    probe = tmp_path / "exercise04.py"
    probe.write_text('assert session.region_name == "us-east-1"\n'
                     'assert session.get_credentials().access_key == "testing"\n'
                     f'assert resources["scenario"] == "{scenario}"\n'
                     'assert session.client("s3").can_paginate("list_buckets")\n'
                     'assert session.client("rds").can_paginate("describe_db_instances")\n')
    completed = subprocess.run([sys.executable, "-m", "lab", "--scenario", scenario, str(probe)],
                               cwd=root, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
