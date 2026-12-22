# Amazin-CNAPP

A local Python lab for AWS resource discovery and cloud security configuration checks. It uses Boto3, Moto and Botocore Stubber to work with simulated AWS responses without an AWS account.

## Implemented so far

- EC2, S3 and RDS resource discovery using service clients and paginators.
- Nested response traversal and configuration enrichment.
- ClientError handling, independent service execution and complete/partial/failed discovery reporting.
- S3 versioning and bucket-level public access block inspection, distinguishing absent configuration from denied access.
- Initial security findings for EC2 metadata token requirements and EBS volume encryption.
- Volume-to-instance attachment relationships retained as evidence.

The implementation uses lists and dictionaries to separate collected configuration from findings, including resource identifiers, observed evidence, evaluation status and reason.

## Current work

Security group evidence collection is in progress. The latest checkpoint still needs handling for missing ingress permissions and address lists, plus a correction to its error handler. Remaining configuration checks and the combined coverage/results summary are unfinished.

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

The current collector runs in six posture scenarios; `ex5-missing` still stops at missing security-group permissions. The pending work is recorded in the latest source checkpoint's commit description.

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
