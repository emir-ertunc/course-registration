# Test results on AWS

2026-12-26 15:47 UTC, eu-north-1. Created by scripts/run_scenarios.py, input files are in data/requests.

| Test | Scenario | Input file | Expected | Actual | Result |
|---|---|---|---|---|---|
| T1 | Valid registration request | T01-valid.json | APPROVED, SE3355-02: APPROVED, SE4402-01: APPROVED, SE4458-01: APPROVED, notificationStatus: SENT | APPROVED, SE3355-02: APPROVED, SE4402-01: APPROVED, SE4458-01: APPROVED, notificationStatus: SENT | PASS |
| T2 | Inactive student | T02-inactive-student.json | REJECTED, SE4402-01: REQUEST_REJECTED, reasons: STUDENT_NOT_ELIGIBLE | REJECTED, SE4402-01: REQUEST_REJECTED, reasons: STUDENT_NOT_ELIGIBLE | PASS |
| T2b | Unknown student | T02b-unknown-student.json | REJECTED, SE4402-01: REQUEST_REJECTED, reasons: STUDENT_NOT_FOUND | REJECTED, SE4402-01: REQUEST_REJECTED, reasons: STUDENT_NOT_FOUND | PASS |
| T2c | Invalid registration information | T02c-invalid-request.json | REJECTED, reasons: INVALID_STUDENT_ID + INVALID_SEMESTER + INVALID_COURSES | REJECTED, reasons: INVALID_STUDENT_ID + INVALID_SEMESTER + INVALID_COURSES | PASS |
| T3 | Outstanding tuition payments | T03-outstanding-tuition.json | REJECTED, ENG4401-01: REQUEST_REJECTED, SE4402-01: REQUEST_REJECTED, reasons: OUTSTANDING_TUITION | REJECTED, ENG4401-01: REQUEST_REJECTED, SE4402-01: REQUEST_REJECTED, reasons: OUTSTANDING_TUITION | PASS |
| T4 | Prerequisite not satisfied (SE2230 was failed) | T04-missing-prerequisite.json | PARTIALLY_APPROVED, ENG4401-01: APPROVED, SE4458-01: PREREQUISITE_NOT_MET | PARTIALLY_APPROVED, ENG4401-01: APPROVED, SE4458-01: PREREQUISITE_NOT_MET | PASS |
| T5 | Course section without available capacity | T05-full-section.json | PARTIALLY_APPROVED, SE4402-01: APPROVED, SE4475-01: SECTION_FULL | PARTIALLY_APPROVED, SE4402-01: APPROVED, SE4475-01: SECTION_FULL | PASS |
| T6 | Multiple courses, all evaluated | T06-multiple-courses.json | PARTIALLY_APPROVED, MATH2261-02: APPROVED, SE4402-07: SECTION_NOT_FOUND, SE4458-01: APPROVED, SE4490-01: PREREQUISITE_NOT_MET, SE9999-01: COURSE_NOT_FOUND | PARTIALLY_APPROVED, MATH2261-02: APPROVED, SE4402-07: SECTION_NOT_FOUND, SE4458-01: APPROVED, SE4490-01: PREREQUISITE_NOT_MET, SE9999-01: COURSE_NOT_FOUND | PASS |
| T7 | Timetable conflict inside one request | T07-conflict-in-request.json | PARTIALLY_APPROVED, MATH2261-01: TIMETABLE_CONFLICT, SE4458-01: APPROVED | PARTIALLY_APPROVED, MATH2261-01: TIMETABLE_CONFLICT, SE4458-01: APPROVED | PASS |
| T8 | Maximum credit limit (6) exceeded | T08-credit-limit.json | PARTIALLY_APPROVED, MATH2261-02: CREDIT_LIMIT_EXCEEDED, SE4402-01: APPROVED, SE4458-01: APPROVED | PARTIALLY_APPROVED, MATH2261-02: CREDIT_LIMIT_EXCEEDED, SE4402-01: APPROVED, SE4458-01: APPROVED | PASS |
| T9 | Temporary failure of the tuition check (2 times) | T09-temporary-failure.json | APPROVED, SE4402-01: APPROVED | APPROVED, SE4402-01: APPROVED | PASS |
| T10 | Permanent failure while enrolling | T10-permanent-failure.json | FAILED, failureError: PermanentServiceError | FAILED, failureError: PermanentServiceError | PASS |
| T10b | Permanent failure of the notification | T10b-notification-failure.json | APPROVED, ENG4401-01: APPROVED, notificationStatus: FAILED | APPROVED, ENG4401-01: APPROVED, notificationStatus: FAILED | PASS |
| T12 | Enrolment and capacity are updated | T12-capacity-update.json | APPROVED, SE2230-01: APPROVED, enrolledCount of SE2230-01: 1 | APPROVED, SE2230-01: APPROVED, enrolledCount of SE2230-01: 1 | PASS |
| T7b | Timetable conflict with an existing enrolment | T07b-conflict-with-enrolment.json | REJECTED, MATH2261-01: TIMETABLE_CONFLICT | REJECTED, MATH2261-01: TIMETABLE_CONFLICT | PASS |
| T11 | Duplicate of the T1 request | T11-duplicate-of-T01.json | APPROVED, SE3355-02: APPROVED, SE4402-01: APPROVED, SE4458-01: APPROVED, duplicateAttempts: 1 | APPROVED, SE3355-02: APPROVED, SE4402-01: APPROVED, SE4458-01: APPROVED, duplicateAttempts: 1 | PASS |
| E1 | Two students, one last place (SE4410-01) | E1a-last-place, E1b-last-place | one APPROVED, one REJECTED | REJECTED, SE4410-01: SECTION_FULL; APPROVED, SE4410-01: APPROVED | PASS |
| E2 | One student, two requests that together exceed the credit limit | E2a-credit-race, E2b-credit-race | one APPROVED, one REJECTED | APPROVED, SE4402-01: APPROVED, SE4458-01: APPROVED; REJECTED, ENG4401-01: CREDIT_LIMIT_EXCEEDED, MATH2261-02: CREDIT_LIMIT_EXCEEDED | PASS |
| ALL | enrolledCount = number of enrolments, nobody over a limit | - | no errors | no errors | PASS |
| T13 | Scheduled report | reports/2026-FALL/2026-12-26T15-51-59.202Z.json | report with processed requests > 0 | 17 processed, full: SE4410-01, SE4475-01 | PASS |
