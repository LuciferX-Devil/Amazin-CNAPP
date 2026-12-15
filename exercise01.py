import boto3

ec2 = session.client("ec2")

response = ec2.describe_instances()
count=0
for reserves in response["Reservations"]:
    for instants in reserves["Instances"]:
        print("Instance ",count+1)
        print(instants.get("InstanceId","InstanceId unavailable"))
        count+=1
        print(instants.get("InstanceType","InstanceType unavailable"))
        print(instants.get("State").get("Name","State unavailable"))
        print(instants.get("PrivateIpAddress","Private IP address unavailable"))
        print(instants.get("PublicIpAddress","Public IP address not available"))
        for interface in instants["NetworkInterfaces"]:
            print(interface.get("VpcId"))
        print(instants.get("SubnetId","SubnetID unavailable"))
        for sg in instants.get("SecurityGroups",[]):
            print(sg.get("GroupId","Group Id unavailable"))
