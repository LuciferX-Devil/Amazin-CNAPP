from botocore.exceptions import ClientError

ec2 = session.client("ec2")
paginator = ec2.get_paginator("describe_instances")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
pagecount=0; reservationcount=0; instancecount=0;
try:
    for page in pages:
        pagecount+=1
        for reservation in page["Reservations"]:
            reservationcount+=1
            for instance in reservation["Instances"]:
                print("Instance ID: ",instance.get("InstanceId","InstanceId unavailable"))
                instancecount+=1
except ClientError as e:
    if(pagecount==0):
        print("STATUS: FAILED")
    else:
        print("STATUS: PARTIAL")
    print("Error: ",e.response["Error"]["Code"])
    print("Reason: ",e.response["Error"]["Message"])
else:
    print("STATUS: COMPLETE")
    print("Error: None\nReason:N/A")
print("Page count: ",pagecount)
print("Reservation count",reservationcount)
print("Instance count",instancecount)