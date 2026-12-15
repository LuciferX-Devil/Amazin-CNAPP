import json

def seed(session):
    ec2 = session.client("ec2")
    vpc = ec2.create_vpc(CidrBlock="10.42.0.0/16")["Vpc"]["VpcId"]
    subnets = {}
    for name, cidr, az in [("public", "10.42.1.0/24", "us-east-1a"),
                           ("private", "10.42.2.0/24", "us-east-1b")]:
        sid = ec2.create_subnet(VpcId=vpc, CidrBlock=cidr, AvailabilityZone=az)["Subnet"]["SubnetId"]
        ec2.modify_subnet_attribute(SubnetId=sid, MapPublicIpOnLaunch={"Value": name == "public"})
        subnets[name] = sid
    gateway = ec2.create_internet_gateway()["InternetGateway"]["InternetGatewayId"]
    ec2.attach_internet_gateway(InternetGatewayId=gateway, VpcId=vpc)
    route = ec2.create_route_table(VpcId=vpc)["RouteTable"]["RouteTableId"]
    ec2.create_route(RouteTableId=route, DestinationCidrBlock="0.0.0.0/0", GatewayId=gateway)
    ec2.associate_route_table(RouteTableId=route, SubnetId=subnets["public"])
    manifest = {"vpc": vpc, "subnets": subnets, "instances": {}, "security_groups": {}, "volumes": {},
                "buckets": {}, "databases": {}, "users": {}, "roles": {}, "policies": {}}
    iam = session.client("iam")
    s3 = session.client("s3")
    rds = session.client("rds")
    rds.create_db_subnet_group(DBSubnetGroupName="lab-subnets", DBSubnetGroupDescription="Local fixture",
                               SubnetIds=list(subnets.values()))
    for posture in ("restricted", "exposed"):
        secure = posture == "restricted"
        sg = ec2.create_security_group(GroupName=f"lab-{posture}", Description="Educational fixture", VpcId=vpc)["GroupId"]
        ec2.authorize_security_group_ingress(GroupId=sg, IpPermissions=[{
            "IpProtocol": "tcp", "FromPort": 443 if secure else 22, "ToPort": 443 if secure else 22,
            "IpRanges": [{"CidrIp": "10.42.0.0/16" if secure else "0.0.0.0/0"}]}])
        instance = ec2.run_instances(ImageId="ami-0123456789abcdef0", MinCount=1, MaxCount=1,
            InstanceType="t3.micro", SubnetId=subnets["private" if secure else "public"], SecurityGroupIds=[sg],
            MetadataOptions={"HttpTokens": "required" if secure else "optional"},
            TagSpecifications=[{"ResourceType": "instance", "Tags": [{"Key": "Name", "Value": f"lab-{posture}"}]}])["Instances"][0]["InstanceId"]
        volume = ec2.create_volume(AvailabilityZone="us-east-1a", Size=8, VolumeType="gp3", Encrypted=secure)["VolumeId"]
        bucket = f"cnapp-local-{posture}"
        s3.create_bucket(Bucket=bucket)
        s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
            k: secure for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")})
        if secure:
            s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
        else:
            s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{
                "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{bucket}/*"}]}))
        db = f"lab-{posture}"
        rds.create_db_instance(DBInstanceIdentifier=db, DBInstanceClass="db.t3.micro", Engine="postgres",
            MasterUsername="labuser", MasterUserPassword="DummyLocalOnly123!", AllocatedStorage=20,
            StorageEncrypted=secure, PubliclyAccessible=not secure, BackupRetentionPeriod=7 if secure else 0,
            DBSubnetGroupName="lab-subnets", VpcSecurityGroupIds=[sg])
        user = f"lab-{posture}"
        iam.create_user(UserName=user)
        policy = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
            "Action": "s3:GetObject" if secure else "*", "Resource": f"arn:aws:s3:::{bucket}/*" if secure else "*"}]}
        policy_arn = iam.create_policy(PolicyName=f"lab-{posture}", PolicyDocument=json.dumps(policy))["Policy"]["Arn"]
        role = iam.create_role(RoleName=f"lab-{posture}", AssumeRolePolicyDocument=json.dumps({
            "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"AWS": f"arn:aws:iam::123456789012:user/{user}"} if secure else "*",
            "Action": "sts:AssumeRole"}]}))["Role"]["Arn"]
        iam.attach_user_policy(UserName=user, PolicyArn=policy_arn)
        iam.attach_role_policy(RoleName=f"lab-{posture}", PolicyArn=policy_arn)
        for key, value in [("instances", instance), ("security_groups", sg), ("volumes", volume),
                           ("buckets", bucket), ("databases", db), ("users", user), ("roles", role), ("policies", policy_arn)]:
            manifest[key][posture] = value
    return manifest
