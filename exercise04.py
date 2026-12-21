from botocore.exceptions import ClientError

print("S3")
s3 = session.client("s3")
paginator_S3 = s3.get_paginator("list_buckets")
pages_S3 = paginator_S3.paginate(PaginationConfig = {"PageSize":1})
s3_pagecount=0
s3_bucketcount=0
s3_enrichment="COMPLETE"
s3_enrichcount=0
s3_unriched=0
s3flag="COMPLETE"
s3err="NO_ERR"
try:
    for page_S3 in pages_S3:
        s3_pagecount+=1
        for bucket in page_S3["Buckets"]:
            s3_enrichment1=0
            s3_enrichment2=0
            s3_bucketcount+=1
            print("NAME: ",bucket["Name"])
            print("  CREATION_DATE: ",bucket["CreationDate"])
            try:
                print("  VERSIONING STATUS: ",s3.get_bucket_versioning(Bucket=bucket["Name"]).get("Status","NOT_ENABLED").upper())
            except ClientError as e:
                print("  VERSIONING STATUS: UNKNOWN")
                print("  Versioning Status Error: ",e.response["Error"]["Code"])
                print("  Versioning Status Error Msg: ",e.response["Error"]["Message"])
                s3_enrichment2=1
            try:
                PAB=s3.get_public_access_block(Bucket=bucket["Name"])
                print("  PABC STATUS: CONFIGURED")
                print("  BlockPublicAcls: ",PAB["PublicAccessBlockConfiguration"].get("BlockPublicAcls","UNKNOWN"))
                print("  IgnorePublicAcls: ",PAB["PublicAccessBlockConfiguration"].get("IgnorePublicAcls","UNKNOWN"))
                print("  BlockPublicPolicy: ",PAB["PublicAccessBlockConfiguration"].get("BlockPublicPolicy","UNKNOWN"))
                print("  RestrictPublicBuckets: ",PAB["PublicAccessBlockConfiguration"].get("RestrictPublicBuckets","UNKNOWN"))
            except ClientError as e:
                if e.response["Error"]["Code"] == "NoSuchPublicAccessBlockConfiguration":
                    print("  PABC STATUS: ABSENT")
                elif e.response["Error"]["Code"] == "AccessDenied":
                    print("  PABC STATUS: UNKNOWN")
                    s3_enrichment1=1
                else:
                    print("  PABC STATUS:UNKNOWN")
                    s3_enrichment1=1
                print("  PABC Status Error: ",e.response["Error"]["Code"])
                print("  PABC Status Error msg: ",e.response["Error"]["Message"])
            if s3_enrichment1==1 or s3_enrichment2==1:
                s3_enrichment="PARTIAL"
                s3_unriched+=1
            else:
                s3_enrichcount+=1
except ClientError as e:
    s3err=e.response["Error"]["Code"]+e.response["Error"]["Message"]
    if(s3_pagecount==0):
        s3flag="FAILED"
        s3_enrichment="NOT_ATTEMPTED"
    elif(s3_pagecount>0):
        s3flag="PARTIAL"


print("==============================================================================\nRDS")
rds = session.client("rds")
paginator_RDS = rds.get_paginator("describe_db_instances")
pages_RDS = paginator_RDS.paginate(PaginationConfig={"PageSize":20})
rds_pagecount=0
rds_instcount=0
rds_flag="COMPLETE"
rdserr="NO_ERR"
try:
    for page_RDS in pages_RDS:
        rds_pagecount+=1
        for DB in page_RDS["DBInstances"]:
            rds_instcount+=1
            print(DB["DBInstanceIdentifier"])
            print(" ",DB["Engine"])
            print(" ",DB["DBInstanceStatus"])
            print(" ",DB["PubliclyAccessible"])
            print(" ",DB["StorageEncrypted"])
            print(" ",DB["BackupRetentionPeriod"])
            print(" ",DB["DBSubnetGroup"]["VpcId"])
            for GrpID in DB["VpcSecurityGroups"]:
                print(" ",GrpID["VpcSecurityGroupId"])
except ClientError as e:
    rdserr=e.response["Error"]["Code"] + e.response["Error"]["Message"]
    if(rds_pagecount==0):
        rds_flag="FAILED"
    elif(rds_pagecount>0):
        rds_flag="PARTIAL"


print("=============================================================================\nS3 SUMMARY")
print("Discovery Status: ",s3flag)
print("Discovery Pages: ",s3_pagecount)
print("Buckets Discovered: ",s3_bucketcount)
print("Enrichment Status: ",s3_enrichment)
print("Buckets fully inspected: ",s3_enrichcount)
print("Buckets with inspection errors: ",s3_unriched)
print("Discovery error: ", s3err)

print("=============================================================================\nRDS SUMMARY")
print("Discovery Status: ",rds_flag)
print("Discovery Pages: ",rds_pagecount)
print("Instances Discovered: ",rds_instcount)
print("Discovery error: ", rdserr)

if(s3flag=="COMPLETE" and s3_enrichment=="PARTIAL" and rds_flag=="COMPLETE"):
    print("ex4-success")
elif(s3flag=="COMPLETE" and s3_enrichment=="COMPLETE" and rds_flag=="COMPLETE"):
    print("ex4-empty")
elif(s3flag=="FAILED" and s3_enrichment=="NOT_ATTEMPTED" and rds_flag=="COMPLETE"):
    print("ex4-s3-denied")
elif(s3flag=="COMPLETE" and s3_enrichment=="PARTIAL" and rds_flag=="FAILED"):
    print("ex4-rds-denied")
