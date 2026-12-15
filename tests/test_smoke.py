import json
import socket
import pytest
from botocore.httpsession import URLLib3Session
from botocore.stub import Stubber

def test_infrastructure(infrastructure):
    s, r = infrastructure
    ec2 = s.client("ec2")
    instances = ec2.describe_instances(InstanceIds=list(r["instances"].values()))["Reservations"]
    assert sum(len(x["Instances"]) for x in instances) == 2
    assert ec2.describe_vpcs(VpcIds=[r["vpc"]])["Vpcs"]
    subnets = ec2.describe_subnets(SubnetIds=list(r["subnets"].values()))["Subnets"]
    assert {x["MapPublicIpOnLaunch"] for x in subnets} == {True, False}
    assert len(ec2.describe_security_groups(GroupIds=list(r["security_groups"].values()))["SecurityGroups"]) == 2
    volumes = ec2.describe_volumes(VolumeIds=list(r["volumes"].values()))["Volumes"]
    assert {v["Encrypted"] for v in volumes} == {True, False}
    s3 = s.client("s3")
    assert len(s3.list_buckets()["Buckets"]) == 2
    assert s3.get_public_access_block(Bucket=r["buckets"]["restricted"])["PublicAccessBlockConfiguration"]["BlockPublicPolicy"]
    assert json.loads(s3.get_bucket_policy(Bucket=r["buckets"]["exposed"])["Policy"])["Statement"][0]["Principal"] == "*"
    dbs = s.client("rds").describe_db_instances()["DBInstances"]
    assert {d["StorageEncrypted"] for d in dbs} == {True, False}
    assert {d["PubliclyAccessible"] for d in dbs} == {True, False}
    iam = s.client("iam")
    assert len(iam.list_users()["Users"]) == 2
    assert len(iam.list_roles()["Roles"]) == 2
    assert len(iam.list_policies(Scope="Local")["Policies"]) == 2
    for arn in r["roles"].values():
        result = s.client("sts").assume_role(RoleArn=arn, RoleSessionName="local-learning")
        assert result["Credentials"]["SessionToken"]

def test_network_boundary(local_only):
    with pytest.raises(RuntimeError, match="outbound"):
        socket.create_connection(("example.com", 443))
    with pytest.raises(RuntimeError, match="outbound"):
        URLLib3Session().send(None)

    with pytest.raises(RuntimeError, match="outbound"):
        local_only.client("sts", endpoint_url="https://example.com").get_caller_identity()

def test_stubber_scaffold(local_only):

    client = local_only.client("iam")
    with Stubber(client) as stub:
        stub.add_response("get_account_summary", {"SummaryMap": {"Users": 2}}, {})
        assert client.get_account_summary()["SummaryMap"]["Users"] == 2
        stub.assert_no_pending_responses()

def test_fixture_contrasts(infrastructure):
    s, r = infrastructure
    ec2 = s.client("ec2")
    for posture in ("restricted", "exposed"):
        secure = posture == "restricted"
        instance = ec2.describe_instances(InstanceIds=[r["instances"][posture]])["Reservations"][0]["Instances"][0]
        assert instance["MetadataOptions"]["HttpTokens"] == ("required" if secure else "optional")
        group = ec2.describe_security_groups(GroupIds=[r["security_groups"][posture]])["SecurityGroups"][0]
        assert group["IpPermissions"][0]["IpRanges"][0]["CidrIp"] == ("10.42.0.0/16" if secure else "0.0.0.0/0")
        attached = s.client("iam").list_attached_role_policies(RoleName=f"lab-{posture}")["AttachedPolicies"]
        assert attached[0]["PolicyArn"] == r["policies"][posture]
    public_tables = ec2.describe_route_tables(Filters=[{"Name": "association.subnet-id", "Values": [r["subnets"]["public"]]}])["RouteTables"]
    assert any(route.get("DestinationCidrBlock") == "0.0.0.0/0" for t in public_tables for route in t["Routes"])

def test_dummy_credentials(local_only):
    import os
    assert local_only.get_credentials().access_key == "testing"
    assert os.environ["AWS_SHARED_CREDENTIALS_FILE"] == os.devnull
    assert os.environ["AWS_EC2_METADATA_DISABLED"] == "true"
