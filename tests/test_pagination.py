import socket
import pytest
from lab.__main__ import select_scenario
from lab.pagination import seed_pagination

@pytest.fixture
def pagination_ec2(local_only):
    resources = seed_pagination(local_only)
    return local_only.client("ec2"), resources

def test_moto_pages_cover_all_seeded_instances(pagination_ec2):
    ec2, resources = pagination_ec2
    pages = list(ec2.get_paginator("describe_instances").paginate(PaginationConfig={"PageSize": 5}))
    assert [len(page["Reservations"]) for page in pages] == [5, 5, 2]
    assert all(page.get("NextToken") for page in pages[:-1])
    assert not pages[-1].get("NextToken")
    reservations = [r for page in pages for r in page["Reservations"]]
    instances = [i for r in reservations for i in r["Instances"]]
    ids = [i["InstanceId"] for i in instances]
    expected = set(resources["instances"].values()) | set(resources["pagination"]["extra_instance_ids"])
    assert len(ids) == len(set(ids)) == 14
    assert set(ids) == expected
    assert sorted(len(r["Instances"]) for r in reservations) == [1] * 11 + [3]
    assert any("PublicIpAddress" in instance for instance in instances)
    assert any("PublicIpAddress" not in instance for instance in instances)
    with pytest.raises(RuntimeError, match="outbound"):
        socket.create_connection(("example.com", 443))

def test_manual_token_and_default_page_size(pagination_ec2):
    ec2, _ = pagination_ec2
    first = ec2.describe_instances(MaxResults=5)
    second = ec2.describe_instances(MaxResults=5, NextToken=first["NextToken"])
    third = ec2.describe_instances(MaxResults=5, NextToken=second["NextToken"])
    ids = [{r["ReservationId"] for r in p["Reservations"]} for p in (first, second, third)]
    assert [len(group) for group in ids] == [5, 5, 2]
    assert len(set.union(*ids)) == 12
    assert not third.get("NextToken")
    assert len(list(ec2.get_paginator("describe_instances").paginate())) == 1

def test_empty_results_and_reservation_limit(pagination_ec2):
    ec2, _ = pagination_ec2
    empty = list(ec2.get_paginator("describe_instances").paginate(
        Filters=[{"Name": "tag:Name", "Values": ["not-in-this-lab"]}],
        PaginationConfig={"PageSize": 5}))
    assert len(empty) == 1 and empty[0]["Reservations"] == []
    limited = list(ec2.get_paginator("describe_instances").paginate(
        PaginationConfig={"PageSize": 5, "MaxItems": 5}))
    assert sum(len(p["Reservations"]) for p in limited) == 5
    assert sum(len(r["Instances"]) for p in limited for r in p["Reservations"]) > 5

def test_scenario_selection_preserves_exercise01():
    assert select_scenario("exercise01.py") == "baseline"
    assert select_scenario("exercise02.py") == "pagination"
    assert select_scenario("renamed.py", "pagination") == "pagination"
    assert select_scenario("exercise02.py", "baseline") == "baseline"
    assert select_scenario() == "baseline"

def test_exercise02_entrypoint_injects_pagination_fixture(tmp_path):
    import subprocess
    import sys
    probe = tmp_path / "exercise02.py"
    probe.write_text(
        'assert session.get_credentials().access_key == "testing"\n'
        'assert resources["pagination"]["expected_instances"] == 14\n'
        'print("PAGINATION_CONTEXT_READY")\n'
    )
    result = subprocess.run([sys.executable, "-m", "lab", str(probe)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "PAGINATION_CONTEXT_READY"
