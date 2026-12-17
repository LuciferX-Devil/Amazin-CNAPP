from copy import deepcopy
import json
import socket
import subprocess
import sys

import pytest
from botocore.exceptions import ClientError, ParamValidationError, StubAssertionError, UnStubbedResponseError
from botocore.validate import validate_parameters

from lab.__main__ import select_scenario
from lab.exception_scenarios import SCENARIOS, exception_scenario, representative_pages


@pytest.mark.parametrize("scenario,pages,reservations,instances,request_count", [
    ("ex3-success", 3, 12, 14, 3),
    ("ex3-empty", 1, 0, 0, 1),
    ("ex3-denied-first", 0, 0, 0, 1),
    ("ex3-denied-later", 2, 10, 12, 3),
])
def test_scenario_streams(local_only, scenario, pages, reservations, instances, request_count):
    with exception_scenario(local_only, scenario) as resources:
        ec2 = local_only.client("ec2")
        requests = []
        ec2.meta.events.register("before-parameter-build.ec2.DescribeInstances",
                                 lambda params, **kwargs: requests.append(deepcopy(params)))
        iterator = iter(ec2.get_paginator("describe_instances").paginate(PaginationConfig={"PageSize": 5}))
        assert not requests
        successful = []
        failure = None
        try:
            for page in iterator:
                successful.append(page)
        except ClientError as error:
            failure = error
        assert len(successful) == pages
        assert sum(len(page["Reservations"]) for page in successful) == reservations
        records = [i for page in successful for r in page["Reservations"] for i in r["Instances"]]
        assert len(records) == len({i["InstanceId"] for i in records}) == instances
        assert len(requests) == request_count
        assert resources["expected_counts"] == {
            "successful_pages": pages, "reservations": reservations, "instances": instances,
            "requests_until_end_or_error": request_count,
        }
        if "denied" in scenario:
            assert failure is not None
            assert failure.operation_name == "DescribeInstances"
            assert failure.response["Error"]["Code"] == "UnauthorizedOperation"
            assert failure.response["Error"]["Message"]
            assert failure.response["ResponseMetadata"]["HTTPStatusCode"] == 403
        else:
            assert failure is None
            assert not successful[-1].get("NextToken")
        if scenario == "ex3-success":
            assert [len(page["Reservations"]) for page in successful] == [5, 5, 2]
            assert [sum(len(r["Instances"]) for r in page["Reservations"]) for page in successful] == [7, 5, 2]
            assert any("PublicIpAddress" not in i for i in records)
            assert any("PublicIpAddress" in i for i in records)
        with pytest.raises(UnStubbedResponseError):
            ec2.describe_vpcs()


def test_models_determinism_defaults_and_cleanup(local_only):
    original_client = local_only.client
    shape = original_client("ec2").meta.service_model.operation_model("DescribeInstances").output_shape
    for page in representative_pages():
        validate_parameters({key: value for key, value in page.items() if key != "ResponseMetadata"}, shape)
    invalid = deepcopy(representative_pages()[0])
    invalid["Reservations"] = "not-a-list"
    with pytest.raises(ParamValidationError):
        validate_parameters(invalid, shape)
    with exception_scenario(local_only, "ex3-success"):
        first = list(local_only.client("ec2").get_paginator("describe_instances").paginate())
        second = list(local_only.client("ec2").get_paginator("describe_instances").paginate())
        assert first == second == representative_pages()
        with pytest.raises(RuntimeError, match="outbound"):
            socket.create_connection(("example.com", 443))
        with pytest.raises(ValueError, match="custom endpoints"):
            local_only.client("ec2", endpoint_url="https://example.com")
        with pytest.raises(ValueError, match="us-east-1"):
            local_only.client("ec2", region_name="eu-west-1")
        with pytest.raises(ValueError, match="dummy credentials"):
            local_only.client("ec2", aws_access_key_id="not-lab")
    assert local_only.client == original_client
    assert local_only.client("ec2").describe_instances()["Reservations"] == []


def test_unexpected_tokens_and_filters_fail_closed(local_only):
    with exception_scenario(local_only, "ex3-success"):
        with pytest.raises(StubAssertionError, match="continuation token"):
            local_only.client("ec2").describe_instances(NextToken="unexpected")
        with pytest.raises(StubAssertionError, match="only MaxResults"):
            local_only.client("ec2").describe_instances(Filters=[])


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_cli_selects_scenarios_without_student_changes(tmp_path, scenario):
    probe = tmp_path / "exercise03.py"
    probe.write_text('assert session.get_credentials().access_key == "testing"\n'
                     'client = session.client("ec2")\n'
                     'print(resources["scenario"])\n')
    args = [sys.executable, "-m", "lab", str(probe), "--scenario", scenario]
    result = subprocess.run(args, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == scenario
    manifest = subprocess.run([sys.executable, "-m", "lab", "--scenario", scenario],
                              capture_output=True, text=True, timeout=30)
    assert manifest.returncode == 0, manifest.stderr
    assert json.loads(manifest.stdout)["scenario"] == scenario


def test_exercise03_selection():
    assert select_scenario("exercise03.py") == "ex3-success"
    assert select_scenario("exercise03.py", "ex3-denied-later") == "ex3-denied-later"
    assert select_scenario("exercise01.py") == "baseline"
    assert select_scenario("exercise02.py") == "pagination"
