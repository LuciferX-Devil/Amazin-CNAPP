import boto3

ec2 = session.client("ec2")
paginator = ec2.get_paginator("describe_instances")
pages = paginator.paginate()

for page in pages:
    print(page)
