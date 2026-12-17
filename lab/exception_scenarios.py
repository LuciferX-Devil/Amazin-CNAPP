from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from inspect import signature
from unittest.mock import patch

from botocore.exceptions import StubAssertionError
from botocore.stub import Stubber
from botocore.validate import validate_parameters


SCENARIOS = ("ex3-success", "ex3-empty", "ex3-denied-first", "ex3-denied-later")


def representative_pages():
    reservations = []
    instance_index = 0
    for reservation_index in range(12):
        instances = []
        for _ in range(3 if reservation_index == 0 else 1):
            instance_index += 1
            instance = {
                "InstanceId": f"i-{instance_index:017x}",
                "ImageId": "ami-0123456789abcdef0",
                "InstanceType": "t3.micro",
                "State": {"Code": 16, "Name": "running"},
                "LaunchTime": datetime(2026, 12, 15, tzinfo=timezone.utc),
                "PrivateIpAddress": f"10.42.1.{instance_index + 10}",
                "VpcId": "vpc-0123456789abcdef0",
                "SubnetId": "subnet-0123456789abcdef0",
                "SecurityGroups": [{"GroupId": "sg-0123456789abcdef0", "GroupName": "ex3-lab"}],
                "Tags": [{"Key": "Name", "Value": f"ex3-instance-{instance_index:02d}"}],
            }
            if instance_index % 2 == 0:
                instance["PublicIpAddress"] = f"203.0.113.{instance_index + 10}"
            instances.append(instance)
        reservations.append({
            "ReservationId": f"r-{reservation_index + 1:017x}",
            "OwnerId": "123456789012", "Groups": [], "Instances": instances,
        })
    pages = []
    for index, start in enumerate((0, 5, 10)):
        page = {"Reservations": reservations[start:start + 5],
                "ResponseMetadata": {"HTTPStatusCode": 200, "RequestId": f"ex3-page-{index + 1}"}}
        if index < 2:
            page["NextToken"] = f"ex3-continuation-{index + 1}"
        pages.append(page)
    return pages


@contextmanager
def exception_scenario(session, scenario):
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown exception scenario: {scenario}")
    original_client = session.client
    original_signature = signature(original_client)
    pages = representative_pages()
    if scenario == "ex3-success":
        responses, denied = pages, False
    elif scenario == "ex3-empty":
        responses, denied = [{"Reservations": [], "ResponseMetadata": {"HTTPStatusCode": 200}}], False
    elif scenario == "ex3-denied-first":
        responses, denied = [], True
    else:
        responses, denied = pages[:2], True
    counts = {
        "successful_pages": len(responses),
        "reservations": sum(len(page["Reservations"]) for page in responses),
        "instances": sum(len(r["Instances"]) for page in responses for r in page["Reservations"]),
        "requests_until_end_or_error": len(responses) + int(denied),
    }
    with ExitStack() as stack:
        def client(service_name, *args, **kwargs):
            if service_name != "ec2":
                return original_client(service_name, *args, **kwargs)
            arguments = original_signature.bind(service_name, *args, **kwargs).arguments
            if arguments.get("endpoint_url"):
                raise ValueError("Exercise 3 scenarios do not allow custom endpoints")
            if arguments.get("region_name") not in (None, "us-east-1"):
                raise ValueError("Exercise 3 scenarios cover us-east-1 only")
            for key in ("aws_access_key_id", "aws_secret_access_key", "aws_session_token"):
                if arguments.get(key) not in (None, "testing"):
                    raise ValueError("Exercise 3 scenarios accept only lab dummy credentials")
            ec2 = original_client(service_name, *args, **kwargs)
            stack.callback(ec2.close)
            if ec2.meta.region_name != "us-east-1":
                raise ValueError("Exercise 3 scenarios cover us-east-1 only")
            shape = ec2.meta.service_model.operation_model("DescribeInstances").output_shape
            for page in pages + [{"Reservations": []}]:
                validate_parameters({key: value for key, value in page.items() if key != "ResponseMetadata"}, shape)
            call_index = 0
            def validate_request(params, model, **event_kwargs):
                nonlocal call_index
                expected_token = None if call_index == 0 else f"ex3-continuation-{call_index}"
                if set(params) - {"MaxResults", "NextToken"}:
                    raise StubAssertionError(operation_name=model.name,
                                             reason="This scenario supports only MaxResults and NextToken")
                if params.get("NextToken") != expected_token:
                    raise StubAssertionError(operation_name=model.name, reason="Unexpected continuation token")
                size = params.get("MaxResults")
                if size is not None and (not isinstance(size, int) or not 5 <= size <= 1000):
                    raise StubAssertionError(operation_name=model.name, reason="MaxResults must be 5..1000")
                call_index += 1
            ec2.meta.events.register_first("before-parameter-build.ec2.DescribeInstances", validate_request)
            stub = Stubber(ec2)
            for response in responses:
                stub.add_response("describe_instances", deepcopy(response))
            if denied:
                stub.add_client_error(
                    "describe_instances", service_error_code="UnauthorizedOperation",
                    service_message="You are not authorized to perform this operation (local fixture).",
                    http_status_code=403, response_meta={"RequestId": f"{scenario}-request"},
                )
            stack.enter_context(stub)
            return ec2
        stack.enter_context(patch.object(session, "client", side_effect=client))
        yield {"scenario": scenario, "backend": "Botocore Stubber", "region": "us-east-1",
               "expected_counts": counts, "suggested_page_size": 5}
