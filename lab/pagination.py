from lab.fixtures import seed

def seed_pagination(session):
    resources = seed(session)
    ec2 = session.client("ec2")
    extra_ids = []


    for index in range(10):
        posture = "restricted" if index % 2 == 0 else "exposed"
        count = 3 if index == 0 else 1
        result = ec2.run_instances(
            ImageId="ami-0123456789abcdef0", InstanceType="t3.micro",
            MinCount=count, MaxCount=count,
            SubnetId=resources["subnets"]["private" if posture == "restricted" else "public"],
            SecurityGroupIds=[resources["security_groups"][posture]],
            MetadataOptions={"HttpTokens": "required" if posture == "restricted" else "optional"},
            TagSpecifications=[{"ResourceType": "instance", "Tags": [
                {"Key": "Name", "Value": f"pagination-{index:02d}"},
                {"Key": "Lesson", "Value": "1.3"}]}],
        )
        extra_ids.extend(instance["InstanceId"] for instance in result["Instances"])
    resources["pagination"] = {
        "extra_instance_ids": extra_ids,
        "expected_instances": 14,
        "expected_reservations": 12,
        "suggested_page_size": 5,
    }
    return resources
