# DynamoDB data model

Seven on-demand tables, defined in [infra/template.yaml](../infra/template.yaml). DynamoDB has no fixed
schema; only the keys are declared. PK = partition key, SK = sort key.

```mermaid
erDiagram
    Students ||--o{ AcademicHistory : has
    Students ||--o{ Enrolments : has
    Students ||--o{ Registrations : sends
    Semesters ||--o{ CourseSections : offers
    Courses ||--o{ CourseSections : has
    Courses ||--o{ Courses : "prerequisites"
    CourseSections ||--o{ Enrolments : fills
    Registrations ||--o{ Enrolments : creates
```

| Table | Keys | Other attributes |
|---|---|---|
| Students | PK `studentId` | `name`, `status` (ACTIVE, INACTIVE, …), `tuitionStatus` (PAID, OUTSTANDING), `outstandingAmount`, `maxCredits` |
| Semesters | PK `semester` | `registrationStatus` (OPEN, CLOSED), `registrationStart` |
| Courses | PK `courseId` | `name`, `credits`, `prerequisites` (list of course IDs) |
| CourseSections | PK `courseId`, SK `sectionKey` = `2026-FALL#01` | `semester`, `sectionId`, `maxCapacity`, `enrolledCount`, `timetable` (list of day, start, end) |
| AcademicHistory | PK `studentId`, SK `courseId` | `completionStatus` (PASSED, FAILED, IN_PROGRESS, …) |
| Registrations | PK `registrationId`, SK `itemKey` | three kinds of items, see below |
| Enrolments | PK `studentId`, SK `enrolmentKey` | two kinds of items, see below |

**Registrations** keeps everything about one request under one partition key:

| `itemKey` | Content |
|---|---|
| `REQUEST` | `studentId`, `semester`, `status` (PROCESSING, APPROVED, PARTIALLY_APPROVED, REJECTED, FAILED), `receivedAt`, `processedAt`, `rejectionReasons`, `notificationStatus`, `executionId`, `duplicateAttempts`, `contentHash`, `sourceKey`, `failureError`, `failureCause` |
| `ITEM#01`, `ITEM#02`, … | one per requested course: `courseId`, `sectionId`, `status`, `rejectionReasons` |
| `NOTIFICATION` | `text`, `sentAt` |

**Enrolments**

| `enrolmentKey` | Content |
|---|---|
| `2026-FALL#COURSE#SE4458` | `sectionId`, `credits`, `timetable`, `registrationId`, `enrolledAt`. Credits and timetable are copied, so one query is enough for the schedule check. |
| `2026-FALL#VERSION` | `version`: increased with every committed registration of the student (optimistic locking) |

**Indexes** (both only for the report)

| Index | Keys | Use |
|---|---|---|
| Registrations `semester-index` | PK `reportSemester`, SK `processedAt` | Requests of a semester in a period. Only processed `REQUEST` items have these attributes, so the index contains nothing else. |
| CourseSections `semester-index` | PK `semester`, SK `sectionKey` | All sections of a semester |

Prerequisites are a list inside the course instead of a separate table, because they are always read
together with the course.
