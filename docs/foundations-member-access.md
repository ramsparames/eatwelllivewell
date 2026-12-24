# Foundations member access and welcome email

## What changed

- The member access page is `/foundations/login` on the existing application origin. The member enters her registered email and receives her existing private portal link. No new account or password, no change to existing tokens or coaching history.
- The welcome email contains a branded HTML button, a plain-text alternative, the recovery address and Sushma's reply-to address. First-name greetings preserve mixed-case names and normalise all-uppercase/lowercase names.
- The coach's Sent status means provider acceptance, not verified inbox delivery.
- Recovery uses the same production opt-in and preview test recipient policy as existing Foundations communications. It only selects a unique client with enabled access and a matching enrolled Foundations application. With multiple eligible memberships, the most recent cohort is selected and the existing portal cohort picker remains available.
- Recovery responses do not reveal membership or sending outcome. The request counts use real server time and HMAC-pseudonymised keys; the additive table is pruned to a rolling 24-hour window on new requests. Limits: 3/address/hour, 12/IP/hour, 80 total/hour, 300 total/day. These limits include unknown addresses. Provider errors do not expose details. Existing links remain bearer credentials: do not share them; review Resend click-tracking settings to keep access links private.

## Preview configuration

A Render preview on a non-live branch now refuses to start before database initialization unless the existing test-mode and isolated database confirmation are correctly configured. On the preview only:

- `APP_ENV=preview`
- `FOUNDATIONS_TEST_MODE=1`
- `DATABASE_URL` and `FOUNDATIONS_TEST_DATABASE_URL`: identical URLs for the **isolated** `nourisher_test` database, never the live database.
- `FOUNDATIONS_TEST_EMAIL_TO`: your controlled test inbox.
- `FOUNDATIONS_MEMBER_PORTAL_BASE_URL`: HTTPS preview service origin, without a path (or configure the existing `APP_BASE_URL`).
- Keep the existing session and Resend configuration.

No changes to production environment variables are required if they were already configured for the welcome email. The schema addition is created on startup; no manual destructive migration.

## Manual acceptance check before merge

1. In the isolated preview, confirm an invented applicant and check the formatted welcome email at the configured test inbox. Verify the greeting, actual cohort start date, button, recovery link, and reply-to.
2. Open the portal via the email and check an existing habit/reflection still appears.
3. Visit `/foundations/login` in a private browser window. Request the link using the invented member's registered email. Verify it arrives at the controlled inbox and opens the correct cohort.
4. Enter an unrelated address. Confirm the same on-screen response, and no email. Withdraw the test member and verify recovery no longer returns a link.
5. Check the page on mobile. Repeat requests are capped. No scheduled or bulk messages are sent.

The recovery email uses the existing bearer link rather than a new expiring login system; if a link was shared or compromised, revoke/rotate that access separately. Existing unresolved provider attempts retain their idempotency keys, so a provider may reject retrying a pre-update failed attempt with the updated email content until its original key expires; check the provider before explicitly resending.

Local regression tests use mock email delivery and database contract checks. Smoke-test actual PostgreSQL and Resend in the isolated preview before merging.
