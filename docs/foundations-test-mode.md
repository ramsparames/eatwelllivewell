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

## Graduation and multiple cohorts — acceptance walkthrough

The programme end date is the start date + 111 days (inclusive). Completion is derived from the shared IST programme date, not a destructive change to the enrolment status. Graduation reflections open in published Week 16. Members can save private drafts, then submit a read-only final reflection. Sushma can reopen a submitted reflection for editing; prior answers and feedback are retained. Existing saved reflections become submitted during the one-time migration. Sushma may save a private final review after graduation. Historical learning, action records, weekly reflections, community and messages remain readable; ordinary actions, weekly reflection edits, community posts and private messages are closed after the end date. Coach notes and the final review remain editable.

### Test on the isolated preview

1. Select the January cohort. Set the clock to **3 May 2027** and open Week 16 if not already opened. Submit Ananya's final reflection; verify Sushma can see it in the **Final review** member tab. Publish a fictional coach review and confirm that only Ananya sees it.
2. On **9 May**, the normal Today experience is still available; on **10 May** (the new **After graduation** shortcut), it becomes **My Journey**. Verify the 16-week totals, individual daily, weekly and one-time habit history, reflection and final message. Save a draft, reload and edit it; submit and verify the reflection is read-only. Check the coach sees the submission, can reopen it, and that a new submission is flagged for review. Confirm an old form cannot overwrite it and other members cannot see it. Verify all available learning and progress are retained; no ordinary action, discussion or reflection writes are possible. Check the coach shows Completed and final review counts rather than daily alerts. Refresh or use an old open form to verify the server also rejects archived writes.
3. From the January workspace click **Create a new cohort**, use a fictional name such as May test, start **17 May 2027**, capacity 10, and copy the January curriculum. The new cohort should have 16 closed weeks, no sessions or members, and copied programme materials only. Its start/end dates must be independent.
4. Create a fictional new Foundations application, open its Lead workspace, choose the May test cohort and click **Confirm enrolment**. Verify it appears only in May; previously enrolled January applications remain linked to January. Switch between cohorts in two tabs, and confirm links/forms continue to point to the correct cohort. Open May Week 1, edit its plans, and confirm January history and resource snapshots are unchanged.
5. In May choose **Day 1**. Verify the new member's Today, onboarding and activity. January remains completed. Verify that changing a member URL's cohort ID to a cohort the member has not joined is rejected. A member enrolled in both via distinct applications can choose between their own cohort portals; old links without a cohort ID default to that member's earliest enrolled cohort.
6. Confirm coach views, the member tabs, and Final review work on mobile. Do not copy real member records to the preview.

The preview date remains global to all Foundations cohorts, so a date chosen for a later cohort also changes the effective date of earlier cohorts. Rewinding does not undo reviews or activity. Returning to the actual date restores date-derived statuses. The public marketing launch date is not changed by creating a coach-side cohort; adjust the landing page separately when opening future public recruitment.

### Database rollout

The startup migration adds cohort-specific resource/teaching tables and a graduation table linked to enrolment IDs. Existing global teaching and resource rows are copied into January's cohort-specific tables without overwriting existing rows. Existing published learning snapshots, enrolments, tokens, logs, notes, messages and reflections are retained. New cohorts clone curriculum configuration only; each gets its own week and curriculum IDs. Back up the database before applying to production. First verify the migration, clone and access restrictions against the isolated preview PostgreSQL database.

### Copy weekly sessions

In Weekly Planning, schedule the three session slots in Week 1. Choose a later week, select **Copy sessions from a previous week**, and click **Copy sessions**. Verify the dates retain their weekday relative to the selected week, the IST times and HTTPS links are prefilled, and the names cannot be edited in copy mode. Change a date, time or link, then save and verify the previous week remains unchanged. Cancel a second copy before saving and check that no changes were made. If the destination already has a schedule, confirm the replacement explicitly. Check that an old preview cannot replace a changed schedule, another cohort's sessions are never offered, and completed cohorts remain archived. Copying sessions does not open a week or change any learning or tracking data.

### Overlapping cohorts

Cohorts may start before another cohort finishes, including identical start dates if their names differ. New cohort planning validates against the actual IST calendar date rather than the simulated programme date; real past start dates remain disallowed. In preview, after testing graduation on 10 May 2027, create a fictional second cohort starting 15 March 2027 (assuming that date is still in the real future). Set the global programme date to 5 April 2027 and verify both cohorts are Active, with January in Week 12 and March in Week 4 when their weeks are opened. Open or edit a week in just one cohort; verify the other's schedule, enrolment, action logs and messages are unchanged. On 10 May January is Completed while March is still Active. Each cohort retains its own capacity and graduation date; no data is copied except programme configuration at creation.

### One-click Foundations enrolment

Open a fictional Foundations application in Leads, select its cohort under **Foundations enrolment** (the only cohort with an available seat is preselected), choose **Payment received** or **Payment arrangement agreed**, and click **Confirm enrolment**. This records the coach’s decision; it does not collect money. The welcome email is attempted only after the enrolment commits, according to the sending configuration below. Confirm the CRM stage is Joined Foundations, prior notes and follow-up dates are preserved, the member appears in the correct cohort, and the member-workspace link opens onboarding with access to the private portal link. Confirming again must not allocate a second seat or duplicate the CRM timeline event; an existing enrolment cannot be transferred by confirmation. Full cohorts appear unavailable, completed cohorts are omitted, and capacity is checked again transactionally when saving. Try simultaneous attempts for the last available seat and confirm only one succeeds. Non-Foundations applications cannot be enrolled through this action. Legacy enrolled records with incomplete member setup can be repaired in the same cohort; disabled portal credentials are not re-enabled by this action.

### Essential communications and enrolment safeguards

Only two member messages are automatic: an application acknowledgement and the personal welcome/portal email after explicit enrolment. Both use **Sushma | NourisHer** as the display sender and the configured reply address. There are no scheduled reminders, weekly campaigns or WhatsApp API calls. The lead timeline records acknowledgement outcomes and welcome attempts; the enrolment card shows the latest welcome status, supports a deliberate retry/resend, and never allocates a second seat just to resend.

**Email is off by default.** Existing test enrolments are not backfilled. Preview sends are suppressed unless the below isolated test-inbox settings are deliberately configured.

#### Preview test
1. Verify the isolated preview database and test clock settings above. Reset the programme date to 17 January 2027 for January enrolment if needed.
2. Create a new fictional application. Without test email configuration, its acknowledgement is recorded as suppressed. Confirm without selecting a payment decision; the server must reject it. Choose one and confirm. Verify the seat, welcome status (suppressed), member onboarding and timeline. Repeat confirmation or refresh: no second welcome attempt or seat.
3. For **actual test email delivery**, use a dedicated sandbox/test Resend API key and verified sender. Configure the preview service with:
   - `FOUNDATIONS_TEST_EMAIL_TO`: one controlled inbox you own (not a real member).
   - `RESEND_API_KEY`, `RESEND_FROM_EMAIL`: sending credentials and verified sender; the display name is set by the app.
   - `FOUNDATIONS_REPLY_TO_EMAIL`: Sushma’s reply inbox (otherwise uses `COACH_NOTIFICATION_EMAIL`).
   - `FOUNDATIONS_MEMBER_PORTAL_BASE_URL`: the exact HTTPS **preview backend** origin, e.g. `https://eatwelllivewell-pr-5.onrender.com` (no path/trailing query). Defaults to `APP_BASE_URL`.
   Leave `FOUNDATIONS_MEMBER_EMAILS_ENABLED` unset in preview. The test clock must be correctly configured; all new Foundations member messages go only to the explicitly configured inbox and have a [TEST] subject. Existing internal app notifications remain suppressed by test mode.
4. Submit a new fictional application, check acknowledgement and confirm enrolment; check the test inbox receives the welcome in Sushma’s voice, with the correct cohort start date and private portal link. Open the link in a separate browser profile and verify onboarding. Use **Resend welcome email** from the lead, or **Manage enrolment & welcome email** from the member workspace. Verify the same portal link, unchanged seat count, and an additional timeline event. A stale form must not resend twice. Remove/invalidly configure the sandbox key to test failure; enrolment must remain saved. Restore the key and retry.
5. Change an agreed payment arrangement to received. Confirm the timeline records the decision without collecting or refunding money. Withdraw a fictional member via the explicit confirmation checkbox. Verify seat count falls, this cohort-specific portal URL is rejected, and the withdrawn list and CRM timeline retain her record. If she also belongs to a different cohort through a separate application, that cohort remains accessible. A deliberate new enrolment requires a new payment decision; rejoining the same cohort retains her previous progress.
6. On the cohort overview, expand **WhatsApp group messages** and copy/edit the group announcement or schedule. No private portal links are included. In a member workspace, use the individual WhatsApp check-in or copy the text if no explicit international phone number is available. Confirm nothing sends automatically.

#### Production setup (only after preview approval)
- Back up PostgreSQL and deploy the reviewed branch. Migrations add non-destructive payment/withdrawal columns and an email-attempt table. Historic members retain their existing status, access, tokens and data, with payment unrecorded and welcome not sent/recorded; there is no bulk email.
- Remove all preview flags and test-inbox settings. On the live branch only, set `FOUNDATIONS_MEMBER_EMAILS_ENABLED=1`, a verified sending address/key, Sushma’s reply address and the verified HTTPS production backend portal origin. Non-live Render branches cannot enable live member sending. Verify SPF/DKIM/domain configuration and disable email click-tracking/rewrite for bearer portal links in the sending-domain configuration. Never paste private member links into the group or public logs.
- Provider acceptance is reported as **Sent to email provider**, not guaranteed inbox delivery. Bounces/delivery webhooks are deliberately deferred; check the Resend dashboard and test inbox. Failed or uncertain welcome attempts can be retried; the app uses provider idempotency keys for retries within the provider window. An explicit resend after success starts a new attempt. No scheduler is required. If a process crashes mid-send, wait two minutes, refresh, and retry deliberately. After the provider’s idempotency window a retry may send another copy.
- Payment is a manual record, not a gateway or accounting/refund system. Withdrawal revokes the selected Foundations membership only; it does not disable the shared client-profile token or unrelated services. Do not use withdrawal merely to change the lead stage.
