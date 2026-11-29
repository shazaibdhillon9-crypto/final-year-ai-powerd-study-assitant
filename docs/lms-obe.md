# LMS and outcome workflow
1. Admin: Academic setup → program, semester, course, section. Legacy unlinked sections can be linked through edit.
2. User management → create users, enroll in section. Course workspace shows roster, published content, announcements, deadlines and per-user read progress.
3. Program outcomes → create and approve versioned PLOs. Instructor: Outcomes → select approved PLO versions and weights, set Bloom level, individual CLO threshold and version. Admin approves CLO.
4. Assessments → attach approved CLO ID and contribution weight to questions; publish; students submit; grade and release after deadline.
5. Program outcomes → aggregate released marks across mapped sections, freeze snapshot and download PDF. Missing submissions count as zero, no released mapped items means no evidence. Historical PLO versions are reported separately; cross-section weights are normalized. Default CQI cohort target 60% is a prototype assumption requiring advisor approval.
6. CQI actions → open a below-target action, record implementation, submit follow-up evidence and obtain admin closure.
Remaining acceptance gaps: real file download/version store, lifecycle of historically graded enrollments, migration/constraints for JSON catalog lineage, push notifications, attendance multi-session support, item-level submission history, PDF layout/Unicode QA, institutional policy approval, pilot and full PostgreSQL/browser testing. Do not use private student data in public GitHub.
