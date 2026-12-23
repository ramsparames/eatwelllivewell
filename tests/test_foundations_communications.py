"""Local decision, SQL contract and email transport tests; no real emails."""
import logging
import sys
from datetime import date, datetime, timedelta, timezone, time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch

from app import foundations_communications as ops
from test_foundations_confirm_enrolment import load_functions, ROOT, TODAY

LIVE = dict(FOUNDATIONS_MEMBER_EMAILS_ENABLED="1", APP_ENV="production",
            RENDER_GIT_BRANCH="backend", RESEND_API_KEY="fake",
            RESEND_FROM_EMAIL="Old name <coach@example.com>", COACH_NOTIFICATION_EMAIL="reply@example.com",
            APP_BASE_URL="https://portal.example.com")
TEST = dict(FOUNDATIONS_TEST_MODE="1", DATABASE_URL="fictional", FOUNDATIONS_TEST_DATABASE_URL="fictional",
            RENDER_GIT_BRANCH="foundations-launch-readiness", RESEND_API_KEY="fake",
            RESEND_FROM_EMAIL="coach@example.com", COACH_NOTIFICATION_EMAIL="reply@example.com",
            APP_BASE_URL="https://preview.example.com")


class EmailTest(TestCase):
    def test_only_opted_in_live_or_explicit_isolated_test_recipient(self):
        for env in ({}, dict(LIVE, FOUNDATIONS_MEMBER_EMAILS_ENABLED="0"),
                    dict(LIVE, RENDER_GIT_BRANCH="foundations-launch-readiness"),
                    dict(LIVE, FOUNDATIONS_TEST_MODE="1"), TEST,
                    dict(TEST, FOUNDATIONS_TEST_EMAIL_TO="target@example.com", DATABASE_URL="wrong")):
            with self.subTest(env=env), patch.object(ops.requests, "post") as post:
                self.assertEqual(ops.send_personal_email("member@example.com","subject","text","key",env),
                                 ("suppressed",None))
                post.assert_not_called()

    def test_personal_sender_reply_to_and_provider_status(self):
        with patch.object(ops.requests,"post",return_value=Mock(status_code=200,json=lambda:{"id":"email-id"})) as post:
            self.assertEqual(ops.send_personal_email("member@example.com","subject","text","key",LIVE),("sent","email-id"))
            args=post.call_args.kwargs
            self.assertEqual(args["json"]["from"],"Sushma | NourisHer <coach@example.com>")
            self.assertEqual(args["json"]["reply_to"],"reply@example.com")
            self.assertEqual(args["json"]["to"],["member@example.com"])
            self.assertEqual(args["headers"]["Idempotency-Key"],"key")
            self.assertEqual(args["timeout"],(3,12))

    def test_preview_sends_only_to_configured_test_inbox(self):
        with patch.object(ops.requests,"post",return_value=Mock(status_code=200,json=lambda:{"id":"test-id"})) as post:
            result=ops.send_personal_email("member@example.com","subject","text","key",
                                           dict(TEST,FOUNDATIONS_TEST_EMAIL_TO="test@example.com"))
            self.assertEqual(result,("test_sent","test-id"))
            payload=post.call_args.kwargs["json"]
            self.assertEqual(payload["to"],["test@example.com"])
            self.assertEqual(payload["subject"],"[TEST] subject")

    def test_provider_failure_and_missing_configuration_do_not_report_success(self):
        with patch.object(ops.requests,"post",side_effect=TimeoutError):
            self.assertEqual(ops.send_personal_email("member@example.com","subject","text","key",LIVE),("failed",None))
        with patch.object(ops.requests,"post") as post:
            self.assertEqual(ops.send_personal_email("member@example.com","subject","text","key",
                                                    dict(LIVE,RESEND_API_KEY="")),("failed",None))
            post.assert_not_called()

    def test_welcome_and_acknowledgement_are_personal_and_private(self):
        url=ops.portal_link("private-token",9,LIVE)
        self.assertEqual(url,"https://portal.example.com/foundations/member/private-token?cohort_id=9")
        text=ops.welcome_text("Fictional Member",date(2027,1,18),url)
        self.assertIn("Hi Fictional,",text)
        self.assertIn("18 January 2027",text)
        self.assertIn(url,text)
        self.assertIn("onboarding",text)
        self.assertIn("Warmly,\nSushma",text)
        self.assertNotIn("❤",text)
        self.assertNotIn("Clarity Call",ops.acknowledgement_text("Fictional"))
        for url in ("http://example.com","https://user:pass@example.com","https://example.com/path"):
            with self.assertRaises(ValueError):
                ops.portal_link("token",9,dict(LIVE,APP_BASE_URL=url))

    def test_group_messages_never_share_session_or_portal_bearer_links(self):
        week=dict(week_number=1,group_session_date=date(2027,1,18),group_session_time=time(18),
                  group_session_url="https://example.com/private-session")
        messages=ops.whatsapp_messages(dict(start_date=date(2027,1,18)),week)
        combined=" ".join(text for _,text in messages)
        self.assertIn("Week 1",combined)
        self.assertIn("6:00 PM IST",combined)
        self.assertNotIn("https://",combined)


class OperationalSQLTest(TestCase):
    def setUp(self):
        self.connection=MagicMock()
        self.cursor=self.connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        self.fake=patch.dict(sys.modules,{"app.database":SimpleNamespace(get_connection=lambda:self.connection)})
        self.fake.start()
        self.addCleanup(self.fake.stop)
        self.member=dict(enrollment_id=5,welcome_pending=True,name="Fictional",email="member@example.com",
                         client_email="member@example.com",start_date=date(2027,1,18),
                         access_token="private",enabled=True)

    def sql(self,fragment):
        return [call.args for call in self.cursor.execute.call_args_list if fragment in call.args[0]]

    def test_claim_pending_once_and_skip_repeat_without_pending(self):
        self.cursor.fetchone.side_effect=[self.member,None,{"id":20}]
        claimed=ops.claim_welcome(17,9)
        self.assertEqual(claimed["attempt_id"],20)
        self.assertIn("FOR UPDATE OF e",self.sql("SELECT e.id")[0][0])
        self.assertTrue(self.sql("welcome_pending=FALSE"))
        self.cursor.reset_mock()
        self.cursor.fetchone.side_effect=[dict(self.member,welcome_pending=False)]
        self.assertIsNone(ops.claim_welcome(17,9))
        self.assertFalse(self.sql("INSERT INTO foundations_welcome_attempts"))

    def test_manual_stale_form_cannot_create_duplicate(self):
        last=dict(id=20,status="sent",request_key="old",started_at=datetime.now(timezone.utc))
        self.cursor.fetchone.side_effect=[dict(self.member,welcome_pending=False),last]
        self.assertIsNone(ops.claim_welcome(17,9,manual=True,expected_attempt_id=19))
        self.assertFalse(self.sql("INSERT INTO foundations_welcome_attempts"))

    def test_retry_reuses_provider_key_and_resend_after_success_gets_new_key(self):
        now=datetime.now(timezone.utc)
        for status in ("failed","sent"):
            self.cursor.reset_mock()
            last=dict(id=20,status=status,request_key="old",started_at=now,key_started_at=now)
            self.cursor.fetchone.side_effect=[dict(self.member,welcome_pending=False),last,{"id":21}]
            claimed=ops.claim_welcome(17,9,manual=True,expected_attempt_id=20)
            self.assertEqual(claimed["request_key"]=="old",status=="failed")

    def test_withdraw_releases_only_target_membership_and_never_deletes_data(self):
        self.cursor.fetchone.side_effect=[{"id":17},{"name":"January"},{"id":5},None]
        self.assertTrue(ops.withdraw_membership(17,9))
        self.assertEqual(self.sql("status='withdrawn'")[0][1],(5,))
        self.assertTrue(self.sql("NOT EXISTS"))
        self.assertFalse(self.sql("DELETE"))
        self.assertFalse(self.sql("client_portal_access"))
        self.cursor.reset_mock()
        self.cursor.fetchone.side_effect=[{"id":17},{"name":"January"},None]
        self.assertFalse(ops.withdraw_membership(17,9))
        self.assertFalse(self.sql("status='withdrawn'"))

    def test_withdraw_blocks_while_welcome_is_in_flight(self):
        self.cursor.fetchone.side_effect=[{"id":17},{"name":"January"},{"id":5},{"id":20}]
        with self.assertRaisesRegex(ValueError,"sending"):
            ops.withdraw_membership(17,9)
        self.assertFalse(self.sql("status='withdrawn'"))

    def test_payment_is_explicit_scoped_and_no_charge(self):
        with self.assertRaises(ValueError):
            ops.record_payment(17,9,"pending")
        self.cursor.execute.assert_not_called()
        self.cursor.fetchone.return_value={"id":5}
        self.assertTrue(ops.record_payment(17,9,"arranged"))
        self.assertIn("e.status='enrolled'",self.sql("UPDATE foundations_enrollments")[0][0])
        self.assertEqual(self.sql("UPDATE foundations_enrollments")[0][1],("arranged",17,9,"arranged"))

    def test_no_portal_email_on_disabled_or_mismatched_client(self):
        for member in (dict(self.member,enabled=False),dict(self.member,client_email="other@example.com")):
            with patch.object(ops,"claim_welcome",return_value=dict(member,attempt_id=20,request_key="k")), \
                 patch.object(ops,"finish_welcome") as finish, patch.object(ops,"send_personal_email") as send:
                self.assertEqual(ops.attempt_welcome(17,9),"failed")
                finish.assert_called_once_with(17,20,"failed",None)
                send.assert_not_called()

    def test_suppressed_attempt_is_recorded_without_sending(self):
        with patch.object(ops,"claim_welcome",return_value=dict(self.member,attempt_id=20,request_key="k")), \
             patch.object(ops,"sending_policy",return_value=("suppressed",None)), \
             patch.object(ops,"finish_welcome") as finish, patch.object(ops,"send_personal_email") as send:
            self.assertEqual(ops.attempt_welcome(17,9),"suppressed")
            finish.assert_called_once_with(17,20,"suppressed",None)
            send.assert_not_called()


class OperationsRouteTest(TestCase):
    def setUp(self):
        self.welcome=Mock(return_value="failed")
        self.withdraw=Mock(return_value=True)
        self.payment=Mock(return_value=True)
        self.confirm=Mock(return_value=True)
        self.request=SimpleNamespace(session={},auth=True)
        self.ns=load_functions(ROOT/"app/coach/leads.py",{"confirm_foundations_lead","resend_foundations_welcome",
            "foundations_withdraw","foundations_payment"},dict(Request=object,Form=lambda x:x,
            HTTPException=ValueError, coach_is_logged_in=lambda r:r.auth,_check_enrolment_csrf=Mock(),
            RedirectResponse=lambda url,status_code:SimpleNamespace(url=url,status_code=status_code),
            confirm_foundations_enrolment=self.confirm,attempt_welcome=self.welcome,
            withdraw_membership=self.withdraw,record_payment=self.payment,
            clock_state=lambda:SimpleNamespace(today=TODAY),logging=logging,__name__="test"))
    def test_failed_email_does_not_undo_confirmed_membership(self):
        self.welcome.side_effect=RuntimeError("simulated database failure")
        response=self.ns["confirm_foundations_lead"](self.request,17,9,"csrf","paid")
        self.confirm.assert_called_once_with(17,9,TODAY,"paid")
        self.assertTrue(response.url.endswith("?enrolled=1"))
        self.assertIn("Enrolment was saved",self.request.session["foundations_ops_flash"]["error"])
    def test_withdraw_requires_confirmation_and_csrf(self):
        self.ns["foundations_withdraw"](self.request,17,9,"csrf",False)
        self.withdraw.assert_not_called()
        self.ns["foundations_withdraw"](self.request,17,9,"csrf",True)
        self.withdraw.assert_called_once_with(17,9)
        self.ns["_check_enrolment_csrf"].assert_called_with(self.request,"csrf")
    def test_retry_does_not_repeat_enrolment(self):
        self.ns["resend_foundations_welcome"](self.request,17,9,20,"csrf")
        self.welcome.assert_called_once_with(17,9,manual=True,expected_attempt_id=20)
        self.confirm.assert_not_called()
