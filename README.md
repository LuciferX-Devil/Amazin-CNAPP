# Amazin-CNAPP

A local Python lab for AWS resource discovery and cloud security configuration checks. It uses Boto3, Moto and Botocore Stubber to work with simulated AWS responses without an AWS account.

## Implemented so far

- EC2, S3 and RDS resource discovery using service clients and paginators.
- Nested response traversal and configuration enrichment.
- ClientError handling, independent service execution and complete/partial/failed discovery reporting.
- S3 versioning and bucket-level public access block inspection, distinguishing absent configuration from denied access.
- Initial security findings for EC2 metadata token requirements and EBS volume encryption.
- Volume-to-instance attachment relationships retained as evidence.
- Separate security-group findings for unrestricted SSH and RDP ingress, including IPv4, IPv6, inclusive TCP port ranges and all-protocol permissions.
- Missing security-group permission evidence produces NOT_EVALUATED findings; an explicitly empty permission list remains distinct.

The implementation uses lists and dictionaries to separate collected configuration from findings, including resource identifiers, observed evidence, evaluation status and reason.

## Current work

Completed since the previous checkpoint:

- ✅ Default missing IPv4 and IPv6 address lists without raising an iteration error.
- ✅ Distinguish missing ingress permissions from an explicitly empty permission list.
- ✅ Read security-group API error codes/messages from the exception response.
- ✅ Evaluate unrestricted SSH/RDP rules and emit separate findings per security group.

The current posture collector also records S3 bucket versioning metadata. Successful responses preserve Enabled, Suspended and an absent Status as distinct evidence. S3 security findings and bucket-level public access block evaluation are not implemented yet.

Pending work:

- Isolate S3 configuration failures per bucket so one denied inspection does not stop later bucket inspections.
- Add S3 versioning and public access block findings, distinguishing absent configuration, denied reads and missing attributes.
- Add RDS storage encryption, public accessibility and backup-retention findings.
- Record discovery coverage and service errors separately from security evaluation results.
- Add resource and finding totals, then validate their consistency.
- Use consistent unknown-state labels in raw results and findings, and review incomplete permission attributes before reporting PASS.

Existing SSH/RDP checks evaluate ingress configuration, not effective network reachability. This checkpoint is incomplete.

The simulated infrastructure supports more cases than the current collector implements. A successful fixture test does not mean the corresponding security check has been implemented.

## Run locally

Python 3.12 is the tested runtime. From the project directory in Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
```

Run source files through the guarded lab runner:

```powershell
.\.venv\Scripts\python.exe -m lab exercise04.py
.\.venv\Scripts\python.exe -m lab --scenario ex5-mixed exercise05.py
```

The runner injects a dummy-credential session, creates fresh in-memory resources and discards them on exit. Direct execution of a source file does not activate that boundary.

Available posture scenarios: `ex5-secure`, `ex5-violating`, `ex5-mixed`, `ex5-denied`, `ex5-missing`, `ex5-empty` and `ex5-service-denied`. They provide configuration contrasts, denied reads, missing fields, empty inventories and service failures. Earlier inventory and pagination scenarios remain available through `python -m lab --help`.

The saved posture collector exits successfully in all seven scenarios. Implemented EC2, EBS, SSH and RDP finding counts/statuses are checked against the fixture configurations. In the denied-inspection scenario, S3 versioning inspection prints AccessDenied and stops its current loop; per-bucket recovery remains pending. The RDS service-denial scenario does not validate RDS error handling in this collector because it does not call RDS yet.

Validation for this checkpoint: 63 fixture/guard tests passed and pip check reported no broken requirements. These checks do not establish completion of the remaining S3/RDS evaluations or coverage reporting.

## Project layout

- `exercise*.py`: incremental collector and evaluation implementations.
- `lab/`: simulated infrastructure, scenario selection and network guards.
- `tests/`: fixture, response, pagination and guard checks.
- `requirements.txt`: pinned dependencies.

## Yet to learn

Broader configuration coverage, more complete security evaluations and validation across a wider range of failure cases.

## Scope and limitations

This is a learning project, not a production scanner. The lab uses fictional resources in one dummy account and Region. No live AWS deployment or scanning has been tested.

Moto supplies configuration state; Stubber supplies selected responses and failures. These do not establish real IAM enforcement, effective public access, network reachability or runtime protection. Discovery coverage and security compliance are reported separately.

The guarded runner isolates AWS profile configuration, uses dummy credentials and blocks Python socket/DNS and real Botocore HTTP transport. It is not an operating-system sandbox for subprocesses, native code or deliberate bypasses. No real credentials are needed.
