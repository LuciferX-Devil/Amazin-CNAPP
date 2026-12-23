from botocore.exceptions import ClientError

def SSH_Check(IpPerms):
    Security="PASS"
    Reason="SSH access is restricted at this level."
    for ip in IpPerms:
        if (ip["IpProtocol"] == "-1"):
            for a in ip["Ipv4"]:
                if (a == "0.0.0.0/0"):
                    Security="FAIL"
                    Reason = "All protocols allowed for all Ipv4 address ranges"
            for a in ip["Ipv6"]:
                if (a == "::/0"):
                    Security = "FAIL"
                    Reason= "All protocols allowed for all Ipv6 address ranges"
        start=-1
        end=-1
        if(ip["FromPort"]!=None):
            start=ip["FromPort"]
        if(ip["ToPort"]!=None):
            end=ip["ToPort"]
        check = start<=22<=end
        if (ip["IpProtocol"] in ("tcp","6")):
            for a in ip["Ipv4"]:
                if (a == "0.0.0.0/0") and check:
                    Security="FAIL"
                    Reason= "Port 22 is open on all Ipv4 address ranges."
            for a in ip["Ipv6"]:
                if (a == "::/0") and check:
                    Security = "FAIL"
                    Reason= "Port 22 is open on all Ipv6 address ranges."
    return [Security,Reason]

def RDP_Check(IpPerms):
    Security = "PASS"
    Reason = "RDP access is restricted at this level."
    for ip in IpPerms:
        if ip["IpProtocol"]=="-1":
            for a in ip["Ipv4"]:
                if a=="0.0.0.0/0":
                    Security="FAIL"
                    Reason = "All protocols are allowed on all Ipv4 address ranges."
            for a in ip["Ipv6"]:
                if a == "::/0":
                    Security="FAIL"
                    Reason = "All protocols are allowed on all Ipv6 address ranges."
        start=-1
        end=-1
        if ip["FromPort"]!=None:
            start = ip["FromPort"]
        if ip["ToPort"]!=None:
            end=ip["ToPort"]
        check = start<=3389<=end
        if ip["IpProtocol"] in ("tcp","6"):
            for a in ip["Ipv4"]:
                if check and (a=="0.0.0.0/0"):
                    Security="FAIL"
                    Reason = "Port 3389 is open on all Ipv4 address ranges."
            for a in ip["Ipv6"]:
                if check and (a=="::/0"):
                    Security="FAIL"
                    Reason = "Port 3389 is open on all Ipv6 address ranges."
    return [Security,Reason]

ec2 = session.client("ec2")
paginator = ec2.get_paginator("describe_instances")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
results=[]
finding=[]
try:
    for page in pages:
        for reserve in page["Reservations"]:
            for instance in reserve["Instances"]:
                httptoken=instance.get("MetadataOptions",{}).get("HttpTokens")
                if(httptoken=="optional"):
                    policy="FAIL"
                    reason = "HttpTokens is optional"
                elif(httptoken=="required"):
                    policy="PASS"
                    reason = "HttpTokens is required"
                else:
                    policy="NOT_EVALUATED"
                    reason = "HttpTokens cannot be retrieved"
                result = {"InstanceId" : instance["InstanceId"],
                          "MetadataOptions" : {
                              "HttpEndpoint" : instance.get("MetadataOptions",{}).get("HttpEndpoint","NONE"), 
                              "HttpTokens" : httptoken
                            },
                            "Policy": policy
                        }
                results.append(result)
                find = {"rule_id" : "EC2-001",
                        "account_id" : resources["account"],
                        "region" : ec2.meta.region_name,
                        "service" : "ec2",
                        "resource_type" : "instance",
                        "resource_id" : instance.get("InstanceId","NONE"),
                        "evidence" : httptoken,
                        "status" : policy,
                        "reason" : reason,
                        "error_code" : None
                        }
                finding.append(find)
except ClientError as e:
    print(e.response["Error"]["Code"]+" "+e.response["Error"]["Message"])
else:
    print("Error Code: NONE")

paginator = ec2.get_paginator("describe_volumes")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
try:
    for page in pages:
        for vol in page["Volumes"]:
            encryptstatus = vol.get("Encrypted")
            if(encryptstatus==True):
                status = "PASS"
                reason = "EBS is encrypted."
            elif(encryptstatus==False):
                status = "FAIL"
                reason = "EBS is not encrypted"
            else:
                status = "NOT_EVALUATED"
                reason = "EBS encryption status is not accessible"
            result = {"Volume_Id" : vol.get("VolumeId"),
                      "Encrypted" : encryptstatus,
                      "Attachments" : [
                          {
                              "InstanceId" : a.get("InstanceId"),
                              "Device" : a.get("Device")
                          }
                          for a in vol.get("Attachments",[])
                      ]
            }
            results.append(result)
            find = {
                "rule_id" : "EBS-001",
                "service" : "ec2",
                "account_id" : resources["account"],
                "region" : ec2.meta.region_name,
                "resource_type" : "volume",
                "resource_id" : vol.get("VolumeId"),
                "status" : status,
                "evidence" : {
                    "Encrypted" : encryptstatus,
                    "Attachments" : result["Attachments"]
                },
                "reason" : reason,
                "error_code" : None
            }
            finding.append(find)
except ClientError as e:
    print(e.response["Error"]["Code"] + " " + e.response["Error"]["Message"])
else:
    print("Error Code: NONE")

paginator = ec2.get_paginator("describe_security_groups")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
try:
    for page in pages:
        for secure in page["SecurityGroups"]:
            permissions = secure.get("IpPermissions")
            if(permissions!=None):
                IpPerms = [
                        {
                            "IpProtocol" : a.get("IpProtocol"),
                            "FromPort" : a.get("FromPort"),
                            "ToPort" : a.get("ToPort"),
                            "Ipv4" : [r.get("CidrIp") for r in a.get("IpRanges",[])],
                            "Ipv6" : [r.get("CidrIpv6") for r in a.get("Ipv6Ranges",[])]
                        }
                        for a in permissions
                    ]
                ssh = SSH_Check(IpPerms)
                rdp = RDP_Check(IpPerms)
                result = {
                        "GroupId" : secure.get("GroupId"),
                        "IpPermissions" : IpPerms,
                        "SSH_Check" : ssh[0],
                        "RDP_Check" : rdp[0]
                } 
                find = {
                    "rule_id" : "SG-001",
                    "account_id" : resources["account"],
                    "region" : ec2.meta.region_name,
                    "service" : "ec2",
                    "resource_type" : "security_group",
                    "resource_id" : secure.get("GroupId"),
                    "evidence" : {
                        "IpPerms" : IpPerms
                    },
                    "status" : ssh[0],
                    "reason" : ssh[1],
                    "error_code" : None
                }
                finding.append(find)
                find = {
                    "rule_id" : "SG-002",
                    "account_id" : resources["account"],
                    "region" : ec2.meta.region_name,
                    "service" : "ec2",
                    "resource_type" : "security_group",
                    "resource_id" : secure.get("GroupId"),
                    "evidence" : {
                        "IpPerms" : IpPerms
                    },
                    "status" : rdp[0],                
                    "reason" :  rdp[1],
                    "error_code" : None
                }
                finding.append(find)
            else:
                IpPerms = "NOT ACCESSIBLE"
                result = {
                    "GroupId" : secure.get("GroupId"),
                    "IpPermissions" : IpPerms,
                    "SSH_Check" : "NOT_ACCESSIBLE",
                    "RDP_Check" : "NOT_ACCESSIBLE"
                }
                find = {
                    "rule_id" : "SG-001",
                    "account_id" : resources["account"],
                    "region" : ec2.meta.region_name,
                    "service" : "ec2",
                    "resource_type" : "security_group",
                    "resource_id" : secure.get("GroupId"),
                    "evidence" : {
                        "IpPerms" : None
                    },
                    "status" : "NOT_EVALUATED",
                    "reason" : "IP permissions could not be retrieved.",
                    "error_code" : None
                }
                finding.append(find)
                find = {
                    "rule_id" : "SG-002",
                    "account_id" : resources["account"],
                    "region" : ec2.meta.region_name,
                    "service" : "ec2",
                    "resource_type" : "security_group",
                    "resource_id" : secure.get("GroupId"),
                    "evidence" : {
                        "IpPerms" : None
                    },
                    "status" : "NOT_EVALUATED",                
                    "reason" :  "IP permissions could not be retrieved.",
                    "error_code" : None
                }
                finding.append(find)
            results.append(result)
except ClientError as e:
    print(e.response["Error"]["Code"]+" "+e.response["Error"]["Message"])
else:
    print("Error Code: NONE")
s3 = session.client("s3")
paginator = s3.get_paginator("list_buckets")
pages = paginator.paginate(PaginationConfig = {"PageSize":5})
try:
    for page in pages:
        for bucket in page["Buckets"]:
            version_status = s3.get_bucket_versioning(Bucket=bucket["Name"]).get("Status")
            if(version_status==None):
                result = {
                    "BucketName" : bucket["Name"],
                    "Versioning_Status" : None
                }
            else:
                result = {
                    "BucketName" : bucket["Name"],
                    "Versioning_Status" : version_status
                }
            results.append(result)
except ClientError as e:
    print(e.response["Error"]["Code"]+" "+e.response["Error"]["Message"])
else:
    print("Error Code: NONE")
print("RESULTS:")
print(results)
print("------------------------------------------------------------------------------------")
print("FINDINGS:")
print(finding)