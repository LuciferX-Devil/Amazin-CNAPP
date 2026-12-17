import boto3

ec2 = session.client("ec2")
paginator = ec2.get_paginator("describe_instances")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
pagecount=0
reservationcount=0
instancecount=0

for page in pages:
    pagecount+=1
    for reservation in page["Reservations"]:
        reservationcount+=1
        for instance in reservation["Instances"]:
            print(instance.get("InstanceId","Instance ID unavailable"))
            instancecount+=1
print(pagecount," ",reservationcount," ",instancecount)