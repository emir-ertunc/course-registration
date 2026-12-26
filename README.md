# Serverless University Course Registration System

SE 4458 Software Architecture & Design of Modern Large Scale Systems – Assignment 3 (Group B)

Students register for courses by uploading a JSON file to S3. EventBridge starts a Step
Functions workflow that checks the student and every requested course, enrols the student in
the accepted courses and stores the result in DynamoDB. A second workflow is started every
five minutes by EventBridge Scheduler and writes an occupancy report to S3.

| What | Where |
|---|---|
| Source code | https://github.com/emir-ertunc/course-registration |
| Demo video | VIDEO_URL |
| Workflow definitions (ASL) | [workflows/](workflows) |
| Lambda functions | [lambdas/](lambdas), shared code in [layer/](layer/python/regcommon) |
| All AWS resources (CloudFormation/SAM) | [infra/template.yaml](infra/template.yaml) |
| EventBridge rule and schedule | [events/](events) |
| Data model | [docs/data-model.md](docs/data-model.md) |
| Sample data and request files | [data/](data) |
| Test results on AWS / local | [docs/test-results.md](docs/test-results.md) / [docs/local-test-results.txt](docs/local-test-results.txt) |

**Contents:** [Architecture](#architecture) · [Workflows](#workflows) · [Database](#database) ·
[Assumptions](#business-assumptions-and-design-decisions) · [Deployment](#deployment) ·
[Tests](#test-scenarios-and-results) · [Monitoring](#monitoring) ·
[Architecture questions](#architecture-and-scalability-questions) · [Cost](#cost-analysis) ·
[Limitations](#known-limitations)

## Architecture

```mermaid
flowchart LR
    ST[Student system] -->|"registrations/*.json"| RB[(S3<br/>requests bucket)]
    RB -->|Object Created| EB[EventBridge rule<br/>bucket + key filter]
    EB -->|start| W1[[Registration workflow<br/>Step Functions]]
    EB -.->|could not start| DLQ[SQS dead-letter queue]
    W1 --> L1[10 Lambda functions]
    L1 <--> DB[(DynamoDB<br/>7 tables)]
    W1 -->|mark failures| DB

    SCH[EventBridge Scheduler<br/>every 5 minutes] -->|start| W2[[Reporting workflow<br/>Step Functions]]
    SCH -.->|could not start| DLQ
    W2 --> L2[4 Lambda functions]
    L2 -->|query| DB
    L2 -->|report JSON| RP[(S3<br/>reports bucket)]

    L1 & L2 -.-> CW[CloudWatch<br/>logs, metrics, alarm]
    W1 & W2 -.-> CW
```

- Step Functions decides **what runs next**, Lambda functions contain **one rule each**, and
  DynamoDB is the only source of truth. S3 is only the entrance and the exit.
- **No recursion:** requests and reports are in different buckets, only the requests bucket sends
  events to EventBridge, and the rule accepts only `registrations/*.json`.
- Every Lambda function has its own IAM role with only the actions and tables it needs.
  There are no keys in the code.

### Lambda functions

| Function | Responsibility |
|---|---|
| `validate_request` | Reads the file from S3 and checks its structure |
| `claim_request` | Creates the request record; detects duplicates |
| `check_eligibility` | Student exists and is active, semester is open |
| `check_tuition` | Outstanding tuition payments |
| `check_prerequisites` | One course: prerequisites, already completed |
| `check_section` | One course: section exists, early capacity check |
| `check_schedule` | All courses together: timetable conflicts, credit limit |
| `enrol_courses` | Enrolments, capacity and result in one transaction |
| `save_rejection` | Stores a request in which nothing was approved |
| `send_notification` | Simulated notification (stored and logged) |
| `prepare_report` | Chooses the semester and period |
| `registration_stats` / `section_stats` | Request counts / occupancy per section |
| `store_report` | Writes the report to S3 |

## Workflows

### Course registration

```mermaid
flowchart TD
    A[ValidateRequest] --> B[ClaimRequest] --> C{RouteRequest}
    C -->|duplicate| D([DuplicateIgnored])
    C -->|invalid| E[InvalidRequest]
    C -->|valid| P
    subgraph P[CheckStudent - Parallel]
        P1[CheckEligibility]
        P2[CheckTuition]
    end
    P --> S{StudentDecision}
    S -->|a check failed| SR[StudentRejected]
    S -->|passed| M
    subgraph M[CheckCourses - Map, one iteration per course]
        subgraph Q[CheckCourse - Parallel]
            M1[CheckPrerequisites]
            M2[CheckSection]
        end
    end
    M --> T[CheckSchedule] --> U{ScheduleDecision}
    U -->|no course left| AR[AllCoursesRejected]
    U -->|at least one| N[EnrolCourses]
    N -.->|ConcurrentUpdateError| T
    E & SR & AR --> V[SaveRejection]
    N & V --> O[NotifyStudent] --> Z([RegistrationCompleted])
    O -.->|error| O2[MarkNotificationFailed] --> Z
    N -.->|any other error| F[MarkRequestFailed] --> X([RegistrationFailed])
```

`Catch` arrows to `MarkRequestFailed` exist on every step after `ValidateRequest`; only one is drawn.

| Case | What happens |
|---|---|
| Temporary failure | `Retry`: 4 more attempts, waiting up to 2, 4, 8 and 16 s with random jitter. Only the failed step is repeated. |
| Permanent failure | No retry. `Catch` → status `FAILED` with error and cause → the execution ends in a `Fail` state. |
| Notification failure | The registration is already committed. Only `notificationStatus` becomes `FAILED`; the execution succeeds. |
| Business rejection | Not an error: the execution **succeeds** with the status `REJECTED`. |

`MarkRequestFailed` and `MarkNotificationFailed` write to DynamoDB directly from Step Functions, so
they also work when Lambda is the failing service.

### Reporting

`PrepareReport` → `HasOpenSemester` (Choice) → `CollectStatistics` (Parallel: `RegistrationStats`,
`SectionStats`) → `StoreReport`. The report is saved as `reports/<semester>/<start time>.json`.

## Database

DynamoDB, seven on-demand tables. Keys, attributes and examples are in
[docs/data-model.md](docs/data-model.md). The important decisions:

- **Available capacity is stored** as `enrolledCount` on the section, because it needs an atomic
  condition (`enrolledCount < maxCapacity`) when many students want the same section. Remaining
  places are calculated from it.
- **Total credits are calculated** from the student's enrolments. There are only a few per student,
  so this is one cheap query and there is no second number that could become wrong.
- **All writes of a registration are one transaction** (`TransactWriteItems`): enrolments, section
  counters, request status and course results. Either all of them exist or none.

## Business Assumptions and Design Decisions

**Main decision: courses are approved independently.** A request can be `APPROVED`,
`PARTIALLY_APPROVED` or `REJECTED`. Losing one full course should not cost the student the
others. Problems of the student (status, tuition, semester) reject the whole request.

| # | Question | Decision | Reason | Implementation | Limitation / consequence |
|---|---|---|---|---|---|
| 1 | What is a valid request? | JSON object up to 64 KB; `registrationId` like `REG-1001`, `studentId` like `STU-101`, semester like `2026-FALL`, 1–10 courses with `courseId` and two-digit `sectionId` | Bad files are rejected before any database check | `validate_request` | One malformed course rejects the whole request, because the file itself is broken |
| 2 | File without a usable ID? | It is stored as rejected with a generated ID (`INVALID-…`) | No upload disappears silently | `validate_request`, `save_rejection` | The student cannot be notified personally |
| 3 | Who is eligible? | The student exists, has status `ACTIVE`, and the semester is `OPEN` | Suspended, graduated and inactive students must not register | `check_eligibility` | No advisor approval |
| 4 | Outstanding tuition? | Any `tuitionStatus` other than `PAID` rejects the request, whatever the amount | Simple and strict | `check_tuition` | No instalment plans |
| 5 | When is a prerequisite completed? | Academic history has `PASSED`. `FAILED`, `WITHDRAWN` and `IN_PROGRESS` do not count | The result of a running course is unknown | `check_prerequisites` | Students cannot register before their current grades are entered |
| 6 | Register again for a completed course? | No if passed (`ALREADY_COMPLETED`), yes if failed | Places are for students who need the course | `check_prerequisites` | No retake to improve a grade |
| 7 | Several sections of one course? | Not allowed. In one request the first is used, the second is rejected | A student takes a course once | `check_schedule`; the enrolment key contains the course but not the section | To change section the first enrolment has to be dropped, which is not implemented |
| 8 | Only some courses available? | Available ones are approved: `PARTIALLY_APPROVED` | See above | `check_schedule`, `enrol_courses` | A student who wants "all or nothing" cannot say so |
| 9 | Two requested courses overlap? | The one **earlier in the list** wins | The student controls the priority | `check_schedule` | Back-to-back classes are not a conflict |
| 10 | Credit limit exceeded? | Courses are added in list order. One that does not fit is rejected, and later smaller ones may still fit | Uses the limit well and is predictable | `check_schedule` | Not the best possible combination of credits |
| 11 | When is capacity updated? | Only at the end, in the transaction that creates the enrolment. The earlier check reserves nothing | Rejected requests never use capacity | `enrol_courses` | A course can pass the early check and still be full at the end |
| 12 | What is a duplicate? | The same `registrationId`. The first one wins, even if the content differs (`sameContent: false` in the output) | The file name can change; the ID is the identity of the request | Conditional write in `claim_request`; `duplicateAttempts` is counted | A corrected request needs a new ID |
| 13 | Same courses with a new ID? | Rejected with `ALREADY_ENROLLED` | Protects against a second click | `check_schedule` + unique enrolment key | – |
| 14 | Request failed for a technical reason? | The same ID may be uploaded again | Nothing was written, so it is safe | `claim_request` accepts status `FAILED` | Somebody has to upload the file again |
| 15 | Notification fails? | The registration stays valid, `notificationStatus = FAILED` | A message must not undo or repeat a registration | `Catch` on `NotifyStudent` | No automatic second sending later |
| 16 | Several students, same section, same time? | The first committed transaction gets the place | Fair and safe without locks | Condition in `enrol_courses` | No waiting list |
| 17 | Which period does the report cover? | From the start of registration of the open semester until now. If several are open, the newest | Occupancy is cumulative too, so the numbers belong together | `prepare_report` | It does not show the change since the last report |
| 18 | No requests in the period? | The report is still written, with zeros, a note and all sections | A missing file would look like an error | `store_report` | – |
| 19 | No open semester? | No report, the workflow ends normally | There is nothing to report | `HasOpenSemester` | – |
| 20 | What counts as processed? | Approved, partial and rejected. Technical failures and files without a valid semester are listed separately. Duplicates are not counted | They were never evaluated for the semester | `registration_stats` | – |

`simulateFailure` in a request file is an extension for tests T9 and T10. A real system would remove it.

## Deployment

Needs Python 3.10+ and an AWS profile with admin rights. AWS CLI, SAM CLI and Docker are not needed.

```powershell
pip install boto3
python scripts/deploy.py --profile <profile>          # code + all resources, about 3 minutes
python scripts/seed.py --profile <profile> --reset    # fictional sample data
```

The default region is `eu-north-1` (`--region` changes it). `deploy.py` can be run again after a
change. To register, upload a file from [data/requests](data/requests) to the `registrations/`
folder of the requests bucket (its name is printed by `deploy.py`).

After the demo:

```powershell
python scripts/deploy.py --profile <profile> --schedule off   # only stop the schedule
python scripts/teardown.py --profile <profile>                # delete everything
```

## Test scenarios and results

```powershell
python scripts/run_scenarios.py --profile <profile> --wait-report
```

The script resets the sample data, uploads the files to S3, waits for the workflows that EventBridge
starts, compares the database with the expected result and writes
[docs/test-results.md](docs/test-results.md). Expected results are in
[data/scenarios.json](data/scenarios.json).

| Test | Input file | Expected result |
|---|---|---|
| T1 Valid request | `T01-valid` | `APPROVED`, three enrolments, notification sent |
| T2 Invalid or ineligible | `T02-inactive-student`, `T02b-unknown-student`, `T02c-invalid-request` | `REJECTED` |
| T3 Outstanding tuition | `T03-outstanding-tuition` | `REJECTED` |
| T4 Prerequisite | `T04-missing-prerequisite` | SE4458 rejected, ENG4401 approved |
| T5 No capacity | `T05-full-section` | SE4475 rejected, SE4402 approved |
| T6 Multiple courses | `T06-multiple-courses` | Five courses, each with its own result |
| T7 Timetable conflict | `T07-conflict-in-request`, `T07b-conflict-with-enrolment` | Conflicting course rejected, inside a request and with an existing enrolment |
| T8 Credit limit | `T08-credit-limit` | 3 credits approved, 4 rejected, 3 approved (limit 6) |
| T9 Temporary failure | `T09-temporary-failure` | Two failed attempts, then `APPROVED` |
| T10 Permanent failure | `T10-permanent-failure`, `T10b-notification-failure` | `FAILED` without enrolment / `APPROVED` with a failed notification |
| T11 Duplicate | `T11-duplicate-of-T01` | Ignored, no change in enrolments or capacity |
| T12 Capacity update | `T12-capacity-update` | `enrolledCount` of SE2230-01 goes from 0 to 1 |
| T13 Schedule | – | A new report appears in the reports bucket |
| E1, E2 (extra) | `E1a/b-last-place`, `E2a/b-credit-race` | Two simultaneous requests: exactly one is approved |

**Observations from the run on AWS** (all 20 checks passed):

- A request with three courses used 22 state transitions, as calculated below. Warm executions took about
  one second; the first ones took 8–10 seconds because of Lambda cold starts.
- Our new AWS account allows only 10 concurrent Lambda calls. T6 and T7 were throttled
  (`Lambda.TooManyRequestsException`) and recovered through the normal retries. For this reason the script
  uploads at most three files at a time.
- In E2 the race really happened: the second request got a `ConcurrentUpdateError`, went back to
  `CheckSchedule` and was rejected for the credit limit.

**Local tests** run the same workflow files and Lambda code against a simulated AWS (moto), without an account:

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

They also create the race conditions on purpose: another request is completed exactly between the
check and the enrolment ([tests/test_concurrency.py](tests/test_concurrency.py)).

## Monitoring

- **Step Functions console:** the graph shows the failed step in red, and the event list shows every
  retry. Technical failures have the status *Failed*; business rejections are *Succeeded*.
- **Database:** failed requests contain `failureError` and `failureCause`.
- **CloudWatch Logs:** all functions write JSON lines to one log group (`FunctionLogGroup` output). To
  follow one request in Logs Insights:
  `fields @timestamp, @message | filter @message like "REG-1009" | sort @timestamp`
- **CloudWatch alarm** when a registration workflow fails; dead-letter queue for events that could
  not start a workflow.

## Architecture and Scalability Questions

### 1. Workflow selection

Both workflows are **Standard**.

- **Reliability:** Standard runs each step exactly once unless a retry is configured. Asynchronous
  Express can run a whole execution more than once. Our writes are idempotent, so this would not
  corrupt data, but a registration is an important record.
- **Audit:** every execution can be opened in the console for 90 days. This matters when a student asks
  why a course was rejected. Express only has logs.
- **Duration:** a request takes a few seconds, so the five-minute limit of Express would be enough.
- **Volume and cost:** here Express is better. A request with three courses uses 22 state transitions.
  50,000 requests cost about $27.50 with Standard and below $1 with Express. The amount is small for a
  registration period, so we chose the history. If the volume grew a lot, the course checks (read-only)
  could move to an Express child workflow.

### 2. Database selection

**DynamoDB**, because every access is by a known key (student, course section, registration ID) and no
joins are needed. A Lambda function calls it over HTTP, so there is no connection pool. With RDS,
hundreds of concurrent functions would each open a connection and we would need RDS Proxy. RDS would
make the report easier (`GROUP BY`) and could enforce more rules with constraints, but it costs money
while idle and scales vertically.

On-demand tables grow with the number of Lambda invocations. The limit is a single hot item: one
partition accepts 1,000 write units per second, and a transactional write uses two. All students of a
popular section update the **same** counter, so they get `TransactionConflict` errors long before
the table is busy. These are retried with jitter.

### 3. Parallel processing

| Operations | Order | Why |
|---|---|---|
| Validate → claim → student checks | Sequential | Each needs the previous result; duplicates must stop before any work |
| Eligibility and tuition | Parallel | Both only read, neither needs the other |
| Student checks → course checks | Sequential | Not technically necessary, but a rejected student costs no course checks |
| Courses (Map, 5 at a time) | Parallel | One course's prerequisites and capacity do not depend on another course |
| Prerequisites and section, per course | Parallel | Different tables, no dependency |
| Timetable and credits | Sequential, after the Map | The result depends on which **other** courses were accepted, in order |
| Enrol → notify | Sequential | The message must contain the final result |

### 4. 50,000 requests in ten minutes

That is about 83 requests per second on average, and more in the first minute.

| Part | Load | Default limit in eu-north-1 | Result |
|---|---|---|---|
| Step Functions transitions | 83 × 22 ≈ 1,800/s | 800/s | **First bottleneck:** executions are throttled and become slow |
| Workflow starts | 83/s, higher at the start | 150/s (burst 800) | Only a problem in the opening burst |
| Lambda concurrency | 83 × 13 calls × ~0.15 s ≈ 160 | 1,000, but only 10 in our new account | Fine normally, but the first bottleneck in our account |
| DynamoDB tables | ~2,500 write units/s | On-demand, scales | Fine after warming up |
| Popular section item | All students of one course | See question 2 | **Second bottleneck:** transaction conflicts |

The existing retries absorb short peaks, but a long peak would use up the attempts and mark requests as
`FAILED`.

**With SQS:** EventBridge sends the event to a queue instead of the workflow. A consumer (Lambda with a
maximum concurrency) starts the workflows at a rate the account can handle, for example 35 per second,
which is about 770 transitions. The 50,000 requests are then finished after about 24 minutes instead of
failing. The queue keeps the messages safely in the meantime, its length shows the delay, and a
dead-letter queue collects messages that fail repeatedly. SQS can deliver twice, which `claim_request`
already handles. The change is small: only the target of the EventBridge rule. A FIFO queue with the
student ID as message group would also process the requests of one student in order.

### 5. Data consistency and reliability

**Two students, one last place.** Both can pass `check_section`. `enrol_courses` then increases
`enrolledCount` with the condition `enrolledCount < maxCapacity` in a transaction. DynamoDB serializes
writes to the same item, so the second condition fails and its whole transaction is cancelled. The
function marks this course `SECTION_FULL` and commits the student's other courses. Capacity can never be
exceeded (test E1).

**One student, two requests over the credit limit.** Section counters do not help here, because the
requests contain different courses. Each student therefore has a schedule **version** per semester.
`check_schedule` reads it, and `enrol_courses` increases it only if it still has the same value
(optimistic locking). The slower request gets `ConcurrentUpdateError`, and the workflow goes back to
`CheckSchedule`, which now sees the new enrolments and rejects what does not fit (test E2). The same
mechanism prevents timetable conflicts between two requests.

**Lambda dies after the commit.** The retried call finds the stored result of its own execution and
returns it instead of enrolling again (`test_lost_response_does_not_enrol_twice`).

## Cost analysis

List prices for `eu-north-1` in December 2026, without the free tier. One request with three courses:

| Service | Use per request | Price | 50,000 requests |
|---|---|---|---|
| Step Functions Standard | 22 transitions | $0.025 per 1,000 | $27.50 |
| Lambda (arm64, 256 MB) | 13 calls, ~150 ms each (estimate) | $0.20 per million + $0.0000133334 per GB-s | $0.46 |
| DynamoDB on-demand | ~30 write, ~18 read units (estimate) | $0.67 / $0.1345 per million | $1.13 |
| S3 | 1 PUT, 1 GET | $0.005 per 1,000 / $0.004 per 10,000 | $0.27 |
| EventBridge | 1 event | $1.00 per million | $0.05 |
| **Total** | about $0.0006 | | **about $29** |

- **Step Functions is more than 90% of the cost**, so fewer states save more than faster code. This is why
  rejected students stop before the Map state, and why failures are written without an extra Lambda.
- **Demo:** the scenario run needs a few hundred transitions, which fits in the monthly free tier of 4,000.
- **Schedule:** a report uses 7 transitions. Every five minutes is about 2,000 per day, so the free tier is
  used up in two days, and a full month costs about $1.40. The schedule has to be turned off after the demo.
  An hourly report would stay close to the free tier (about 5,000 transitions per month).
- Nothing costs money per hour: with the schedule off, an idle system costs practically nothing.
- **Azure alternative:** Logic Apps and Functions would use the student credit, but the assignment describes
  AWS services and the expected cost on AWS is close to zero.

## Known limitations

- If an execution is stopped by hand or reaches the ten-minute timeout, its request stays `PROCESSING` and
  the ID is blocked. A cleanup job for old `PROCESSING` records would solve this.
- A course that was rejected for credits is not checked again if another course of the same request loses
  its last place during the commit. The student can send a new request.
- No dropping of courses, no waiting list, no co-requisites, no manual approval.
- `section_stats` returns all sections of a semester in the workflow state (limit 256 KB, about 1,500
  sections). Above that the function should write to S3 instead.
- Request counts in the report come from an eventually consistent index and can be a moment behind.
- Anyone who may write to the requests bucket can register any student. A real system would put an
  authenticated API in front that creates presigned upload URLs.
- A notification that is retried after a timeout could be sent twice.
