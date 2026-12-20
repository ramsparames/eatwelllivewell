# Foundations end-to-end test mode

**Important: use a separate, disposable PostgreSQL database containing only fictional members. Do not enable test mode on the live service or point the preview at a live database.**

## Render preview setup (PR #5)

1. Verify the preview service runs the `foundations-launch-readiness` branch and has a dedicated test PostgreSQL instance. Set its `DATABASE_URL` to that instance's connection string. Do not copy production records.
2. Set `FOUNDATIONS_TEST_MODE=1` and `FOUNDATIONS_TEST_DATABASE_URL` to exactly the same dedicated test connection string. The second value explicitly confirms the selected database. These are server-side secrets; never share the URLs.
3. Do not set `APP_ENV=production`. The clock also refuses to run on the main, master or backend branches when the branch variable is present.
4. Configure separate test-only authentication secrets. Remove production payment, calendar, email and webhook credentials from the preview; use sandbox credentials where needed. The application's existing email module suppresses outgoing emails while this mode is enabled; this does not sandbox third-party services.
5. Redeploy the preview. Log in to the coach workspace. A yellow **Foundations Test Mode** panel should appear. If absent, check the flags, database confirmation and deployed branch.
6. Click **Day 1**. The effective programme date is now 18 January 2027. The database clock is shared across browser sessions, workers, and all test members, including when the coach uses a separate device. The system time and other programmes remain unchanged.

## Acceptance walkthrough

- Enrol fictional people, create/link test portal access, open Week 1.
- On Day 1, open a member portal in another browser profile. Record, undo and re-record habits; submit a reflection; post a community message; send a private question.
- Refresh the coach workspace. Confirm activity, reflection and private message are visible; reply and verify the response in the member portal.
- Change the date to Day 2; confirm a fresh daily checklist and correct prior day history. Check that a stale tab cannot log an action against the new date; refresh it.
- Advance to End of Week 1, exercise weekly and one-time actions; compare three fictional participation patterns.
- Advance to Week 2, open it in Weekly Planning manually, confirm unchanged Week 1 history and continuing/new habits.
- Continue to Week 16 and the first day after the programme.
- Use **Use actual date** to stop simulating. This only resets the clock, not test data.
- Ensure the production service does not have test flags and shows no clock panel.

## Notes

- Publication continues to be coach-controlled. Advancing the date does not publish a week.
- The clock determines Foundations dates for action recording, history, coach activity, reflection availability and planning. Database audit timestamps and message order remain real time. External payments and calendars are not simulated.
- Rewinding the clock does not undo writes. Historical records are retained; use a fresh disposable DB to test a clean journey. There is deliberately no bulk-delete button.
- The matching database URL is an explicit configuration guard, not proof of physical isolation. The operator must verify the database is truly separate.
- Application/onboarding, payment and delivery of actual welcome emails require their own sandbox acceptance tests.
