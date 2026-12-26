# Data model

7 DynamoDB tables (on-demand), defined in [infra/template.yaml](../infra/template.yaml).

```mermaid
erDiagram
    Students ||--o{ AcademicHistory : has
    Students ||--o{ Enrolments : has
    Students ||--o{ Registrations : sends
    Semesters ||--o{ CourseSections : has
    Courses ||--o{ CourseSections : has
    CourseSections ||--o{ Enrolments : fills
    Registrations ||--o{ Enrolments : creates
```

| Table | Partition key | Sort key | Other fields |
|---|---|---|---|
| Students | studentId | | name, status, tuitionStatus, outstandingAmount, maxCredits |
| Semesters | semester | | registrationStatus (OPEN/CLOSED), registrationStart |
| Courses | courseId | | name, credits, prerequisites (list of course IDs) |
| CourseSections | courseId | sectionKey, like `2026-FALL#01` | semester, sectionId, maxCapacity, enrolledCount, timetable |
| AcademicHistory | studentId | courseId | completionStatus (PASSED, FAILED, IN_PROGRESS) |
| Registrations | registrationId | itemKey | see below |
| Enrolments | studentId | enrolmentKey | see below |

Prerequisites are a list in the course, not a separate table, because I always need them together with the course.

**Registrations** has three types of items for each request:

- `REQUEST`: studentId, semester, status, receivedAt, processedAt, rejectionReasons, notificationStatus,
  duplicateAttempts, executionId, and failureError / failureCause if it failed
- `ITEM#01`, `ITEM#02`...: one for each course, with courseId, sectionId, status and rejectionReasons
- `NOTIFICATION`: the text that would be sent to the student

**Enrolments** has two types:

- `2026-FALL#COURSE#SE4458`: sectionId, credits, timetable, registrationId, enrolledAt. Credits and timetable are
  copied here so the schedule check needs only one query. The section is not in the key, so a student can't be in two
  sections of the same course.
- `2026-FALL#VERSION`: a number that goes up with every registration of the student. It is used to detect two
  requests at the same time.

There are two indexes, both only for the report: `semester-index` on Registrations (reportSemester, processedAt) and
`semester-index` on CourseSections (semester, sectionKey).
