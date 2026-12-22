from botocore.exceptions import ClientError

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
            result = {
                "GroupId" : secure.get("GroupId"),
                "IpPermissions" : [
                    {
                        "IpProtocol" : a.get("IpProtocol"),
                        "FromPort" : a.get("FromPort"),
                        "ToPort" : a.get("ToPort"),
                        "Ip" : [r.get("CidrIp") for r in a.get("IpRanges")],
                        "Ipv6" : [r.get("CidrIpv6") for r in a.get("Ipv6Ranges")]
                    }
                    for a in secure["IpPermissions"]
                ]
            }
            results.append(result)
except ClientError as e:
    print(e.response["Error"]["Code"]+" "+["Error"]["Message"])
else:
    print("Error Code: NONE")
print(results)
print(finding)
