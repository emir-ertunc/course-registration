# Course Registration System

SE 4458 Assignment 3, Group B (University)

Source code: https://github.com/emir-ertunc/course-registration
Demo video: https://drive.google.com/file/d/1yncPAVVkBpkkcByp_oCWmtMDUjK5QRfq/view?usp=sharing

A student uploads a JSON file to S3 with the courses they want. EventBridge sees the file and
starts a Step Functions workflow. The workflow checks the student and the courses, enrols the
student in the courses that are fine and saves the result to DynamoDB. There is also a second
workflow which runs every 5 minutes and writes a report to S3.

## Architecture

```mermaid
flowchart LR
    U[Student] -->|JSON file| RB[(S3 requests)]
    RB --> EB[EventBridge rule]
    EB --> W1[[Registration workflow]]
    W1 --> L1[10 Lambdas]
    L1 <--> DB[(DynamoDB)]
    SCH[EventBridge Scheduler] -->|every 5 min| W2[[Reporting workflow]]
    W2 --> L2[4 Lambdas]
    L2 --> DB
    L2 --> RP[(S3 reports)]
    EB -.-> Q[SQS dead letter queue]
    SCH -.-> Q
```

I used two buckets so that a report can never start the registration workflow. The rule also only
accepts keys like `registrations/*.json`. If an event can't start its workflow it goes to the SQS
queue.

Everything is defined in [infra/template.yaml](infra/template.yaml). The workflows are in
[workflows](workflows), the event rule and the schedule are also in [events](events) as JSON, and
the tables are explained in [docs/data-model.md](docs/data-model.md).

Each Lambda does one thing:

| Lambda | What it does |
|---|---|
| validate_request | reads the file and checks the format |
| claim_request | creates the request record, finds duplicates |
| check_eligibility | is the student active, is the semester open |
| check_tuition | unpaid tuition |
| check_prerequisites | prerequisites and already passed courses, for one course |
| check_section | does the section exist, is there a free place |
| check_schedule | timetable conflicts and credit limit, for all courses together |
| enrol_courses | enrols the student and updates the capacity |
| save_rejection | saves a request where nothing was approved |
| send_notification | simulated notification, saved in the table and in the log |
| prepare_report | picks the semester and the dates |
| registration_stats, section_stats | the numbers in the report |
| store_report | writes the report to S3 |

## Workflows

Registration:

```mermaid
flowchart TD
    A[ValidateRequest] --> B[ClaimRequest] --> C{RouteRequest}
    C -->|duplicate| D([DuplicateIgnored])
    C -->|invalid| V[SaveRejection]
    C -->|ok| P[CheckStudent, Parallel:<br/>eligibility + tuition]
    P --> S{StudentDecision}
    S -->|rejected| V
    S -->|ok| M[CheckCourses, Map over the courses:<br/>prerequisites + section in Parallel]
    M --> T[CheckSchedule] --> U{ScheduleDecision}
    U -->|nothing left| V
    U -->|ok| N[EnrolCourses]
    N -.->|ConcurrentUpdateError| T
    N --> O[NotifyStudent]
    V --> O
    O --> Z([RegistrationCompleted])
    N -.->|error| F[MarkRequestFailed] --> X([RegistrationFailed])
```

Every Lambda step has a Retry for temporary errors (4 retries, the wait gets longer each time). If
it still fails, or if the error is permanent, the Catch sets the request to `FAILED` with the error
message and the execution fails. (If ValidateRequest itself fails there is no record yet, so it is only visible in
Step Functions.) If only the notification fails, the registration stays and
`notificationStatus` is set to `FAILED`.

A rejected student is not an error for me, so that execution ends as Succeeded. Failed is only for
technical problems.

Reporting: PrepareReport, then a Choice (is a semester open?), then registration_stats and
section_stats in Parallel, then StoreReport.

## Database

I chose DynamoDB with 7 tables. Available capacity is stored as `enrolledCount` on the section,
because I need the condition `enrolledCount < maxCapacity` when many students want the same
section. Total credits are not stored, they are calculated from the enrolments of the student. That
is only a few items and it can't get out of sync.

The enrolments, the section counters and the result of the request are written in one transaction.
So it can't happen that a place is used but the student is not enrolled.

## Business Assumptions and Design Decisions

The most important one: courses are approved one by one. If one course is full the student still
gets the others and the request is `PARTIALLY_APPROVED`. If the problem is the student (inactive,
unpaid tuition) the whole request is rejected.

| Situation | Decision | Why | Where | Downside |
|---|---|---|---|---|
| What is a valid request? | registrationId, studentId, semester and 1-10 courses in the right format, max 64 KB | no database work for broken files | validate_request | one broken course line rejects the whole file |
| The file has no usable ID | saved as rejected with a generated `INVALID-...` ID | otherwise nobody would know about it | validate_request | the student can't be reached |
| Who is eligible? | student exists, is `ACTIVE`, and the semester is `OPEN` | inactive or graduated students should not register | check_eligibility | no advisor approval |
| Unpaid tuition | any debt blocks registration | simple rule | check_tuition | no instalments |
| When is a prerequisite done? | only if the history says `PASSED` | a course in progress can still be failed | check_prerequisites | grades must be entered before registration |
| Taking a completed course again | not allowed if passed, allowed if failed | places should go to students who need them | check_prerequisites | can't retake for a better grade |
| Two sections of the same course | the first one is used, the second is rejected | nobody takes a course twice | check_schedule, and the key of the enrolment | changing section is not possible |
| Only some courses are available | partial approval | see above | check_schedule, enrol_courses | no "all or nothing" option |
| Two requested courses overlap | the one written first wins | the student decides the priority with the order | check_schedule | a required course can lose if it is written last |
| Too many credits | go through the list, reject what doesn't fit, a smaller course after it can still fit | easy to understand | check_schedule | not always the best combination |
| When is capacity updated? | only at the end, together with the enrolment | rejected requests must not use places | enrol_courses | the place can be lost between the check and the end |
| What is a duplicate? | same registrationId, even if the content is different | the file name can change, the ID should not | claim_request | a corrected request needs a new ID |
| Same courses with a new ID | rejected as `ALREADY_ENROLLED` | student may click twice | check_schedule | it looks like a rejection although the student is enrolled |
| Request failed because of a technical error | the same ID can be uploaded again | nothing was saved, so it is safe | claim_request | someone has to upload it again |
| Notification fails | registration stays valid | a message should not cancel a registration | NotifyStudent Catch | it is not sent again later |
| Same section at the same moment | whoever commits first gets the place | no locks needed | enrol_courses | no waiting list |
| Report period | from the start of registration until now, for the newest open semester | occupancy is also a total | prepare_report | doesn't show what changed since the last report |
| No requests in the period | report is still written, with zeros and a note | a missing file looks like an error | store_report | many almost empty files if nobody registers |

The report counts technical failures and files without a valid semester separately. Duplicates are
not counted.

I added a `simulateFailure` field to the request file so I can show T9 and T10. It is only for testing.

## Setup

You need Python 3.10+ and an AWS profile with admin rights.

```
pip install boto3
python scripts/deploy.py --profile <profile>
python scripts/seed.py --profile <profile> --reset
```

`deploy.py` zips the Lambdas, uploads them and creates the CloudFormation stack (about 3 minutes, region
eu-north-1). It prints the bucket names. To try it, upload a file from [data/requests](data/requests)
to the `registrations/` folder of the requests bucket.

Turn off the schedule, or delete everything:

```
python scripts/deploy.py --profile <profile> --schedule off
python scripts/teardown.py --profile <profile>
```

## Tests

`python scripts/run_scenarios.py --profile <profile> --wait-report` uploads all test files to the real
bucket and compares the database with the expected results. It resets the tables first. My last run is
in [docs/test-results.md](docs/test-results.md), and the report from T13 is in
[docs/sample-report.json](docs/sample-report.json).

| Test | File | Expected |
|---|---|---|
| T1 | T01-valid | all 3 courses approved |
| T2 | T02-inactive-student, T02b-unknown-student, T02c-invalid-request | rejected |
| T3 | T03-outstanding-tuition | rejected |
| T4 | T04-missing-prerequisite | SE4458 rejected, ENG4401 approved |
| T5 | T05-full-section | SE4475 rejected, SE4402 approved |
| T6 | T06-multiple-courses | 5 courses, each one has its own result |
| T7 | T07-conflict-in-request, T07b-conflict-with-enrolment | the conflicting course is rejected |
| T8 | T08-credit-limit | limit is 6: 3 credits ok, 4 rejected, 3 ok |
| T9 | T09-temporary-failure | fails twice, then approved |
| T10 | T10-permanent-failure, T10b-notification-failure | request failed / approved but notification failed |
| T11 | T11-duplicate-of-T01 | ignored, nothing changes |
| T12 | T12-capacity-update | enrolledCount of SE2230-01 becomes 1 |
| T13 | none | scheduled report appears in S3 |
| E1, E2 | E1a, E1b, E2a, E2b | extra: two requests at the same time, only one is approved |

There are also local tests that run the same workflows with moto, so no AWS account is needed:

```
pip install -r requirements-dev.txt
python -m pytest
```

## Monitoring

In the Step Functions console the failed step is red and the retries are in the event list. The error is
also saved in the request record (`failureError`, `failureCause`). All Lambdas write to one CloudWatch
log group, so one request can be followed in Logs Insights:

```
fields @timestamp, @message | filter @message like "REG-1009" | sort @timestamp
```

There is a CloudWatch alarm for failed registration workflows.

## Problems I had

- My AWS account can only run 10 Lambdas at the same time. When many files were uploaded together some
  calls got `TooManyRequestsException`. The retries fixed it, but I changed the test script to upload 3
  files at a time.
- The first requests after a deploy take 8-10 seconds because of cold starts. After that it is about 1
  second.
- moto returned a list for `$.studentChecks[0].passed`, so every student was rejected in the local tests.
  I gave the two results names (`eligibility` and `tuition`) in the workflow, which is also easier to read.
- A file with thousands of nested `[` or with `NaN` first ended as a technical failure. Now both are rejected as
  `INVALID_JSON`.
- moto crashed on Windows in Parallel and Map states because of a very long timeout. There is a small
  workaround in `tests/conftest.py`.
- The local tests failed about once in 20 runs. moto is not thread safe: when it cancels a transaction it puts back an
  old copy of the table, so writes from other threads disappear. Sharing one boto3 resource between threads also broke
  some queries. Now the tests make one DynamoDB call at a time and every simulated Lambda has its own resource. On AWS
  this can't happen, because each running Lambda has its own process.
- I first counted 22 state transitions for a request with 3 courses. The console shows 24 because the start
  and the end also count, so I corrected the costs.

## Architecture and Scalability Questions

**1. Standard or Express?**

I used Standard for both. I can open every execution in the console for 90 days, which is useful when a
student asks why a course was rejected. Also a step is not run twice unless I configured a retry. With
Express an execution can run more than once and I only have logs.

Duration is not a problem for Express, a request takes a few seconds. Express is also cheaper: 50,000
requests with 3 courses cost about $30 with Standard and less than $1 with Express. But $30 for a whole
registration period is fine. If there were many more requests I would move the course checks to an
Express workflow, because they only read data.

**2. RDS or DynamoDB?**

I always read by a known key (student, section, registration ID) and I don't need joins, so DynamoDB fits.
Lambda calls it over HTTP. With RDS every running Lambda would open a connection, and I would need RDS
Proxy. RDS would make the report easier (GROUP BY), but it also costs money when nobody uses it.

The tables are on-demand and scale with the number of Lambdas. The weak point is a popular section: all
students update the same item, and one partition can do 1,000 write units per second (a transactional
write needs 2). Before that limit I would already see transaction conflicts. They are retried.

**3. What runs in parallel?**

- Eligibility and tuition: parallel, both only read.
- The courses: parallel in the Map state (max 5), and for each course prerequisites and section are also
  parallel. One course doesn't need the result of another one here.
- Timetable and credits: must wait for the Map. Whether a course fits depends on which other courses were
  accepted before it.
- Validate, claim, enrol, notify: in this order. Duplicates must be stopped before anything else, and the
  notification needs the final result.
- Student checks before course checks: this could be parallel, but then I would pay for course checks of
  students who are rejected anyway.

**4. 50,000 requests in ten minutes**

That is 83 per second, and probably more in the first minute.

- Step Functions: 83 x 24 is about 2,000 transitions per second. The limit in eu-north-1 is 800. This is the
  first bottleneck.
- Lambda: 83 x 13 calls x 0.15 s (my estimate) needs about 160 at the same time. The normal limit is 1,000,
  but my account only has 10, so for me this would break first.
- DynamoDB: the tables scale, but popular sections get transaction conflicts (question 2).

The retries help with a short peak. With a long peak they run out and requests become `FAILED`.

With SQS the rule would send the event to a queue. A Lambda with limited concurrency reads the queue and
starts about 30 workflows per second (720 transitions). Then 50,000 requests take about 28 minutes, but none
are lost. SQS can deliver a message twice, and claim_request already handles that. Only the target of the
EventBridge rule has to change, plus the new Lambda.

**5. Consistency**

Two students and one last place: both can pass check_section. In enrol_courses the counter is only increased
if `enrolledCount < maxCapacity`. DynamoDB does the two writes one after the other, so the second one fails and
its transaction is cancelled. That course becomes `SECTION_FULL` and the other courses of the student are still
saved. This is test E1.

One student and two requests over the credit limit: the counters don't help, because the courses are different.
So every student has a version number for the semester. check_schedule reads it, and enrol_courses only writes if
it is still the same. If not, it throws `ConcurrentUpdateError` and the workflow goes back to CheckSchedule, which
now sees the new enrolments. This is test E2, and in my run on AWS the conflict really happened.

If a Lambda crashes after the commit, the retry finds the saved result and doesn't enrol again.

## Cost analysis

Prices for eu-north-1, December 2026, without free tier. For 50,000 requests with 3 courses:

| Service | Per request | 50,000 requests |
|---|---|---|
| Step Functions | 24 transitions ($0.025 per 1,000) | $30.00 |
| Lambda | 13 calls, 256 MB, about 150 ms (estimate) | $0.46 |
| DynamoDB | about 30 writes and 18 reads (estimate) | $1.13 |
| S3 | 1 PUT, 1 GET | $0.27 |
| EventBridge | 1 event | $0.05 |
| Total | | about $32 |

Almost everything is Step Functions, so fewer steps save the most. That is one reason why rejected students stop
before the course checks.

The demo itself is free, because 4,000 transitions per month are in the free tier. But the schedule is not: one
report is 9 transitions, so every 5 minutes is about 2,600 per day. The free tier is gone in less than two days and a
full month costs about $1.85. So I turn it off after the demo. Once per hour would cost about $0.06 per month.

Azure (Logic Apps and Functions) was also allowed because of the student credit. I stayed with AWS because the
assignment is written for it and the cost is very low.

## Known limitations

- If an execution is stopped by hand or takes longer than 10 minutes, the request stays `PROCESSING` and its ID can't
  be used again.
- If a course loses its place during the commit, a course that was rejected because of credits is not checked again.
- No dropping of courses and no waiting list.
- section_stats returns all sections at once. The state limit is 256 KB, so it would break with around 1,500 sections.
- The request numbers in the report come from an index and can be a few seconds old.
- Anyone who can write to the bucket can register any student. In a real system there should be an API with login in
  front of it.
- Only files that end with lowercase `.json` are processed.
