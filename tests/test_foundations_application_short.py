import ast
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]

class Fields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names=set()
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in {"input","select","textarea"} and attrs.get("name") not in {None,"website","form_token"}:
            self.names.add(attrs["name"])

class ShortApplicationTest(TestCase):
    def test_form_only_asks_contact_age_readiness_and_consent(self):
        parser=Fields()
        parser.feed((ROOT/"foundations-application.html").read_text())
        self.assertEqual(parser.names,{"name","email","phone","age_range","readiness","consent"})

    def test_server_model_allows_omitted_legacy_fields(self):
        tree=ast.parse((ROOT/"app/application.py").read_text())
        node=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="FoundationsApplicationSubmission")
        fields={n.target.id:n.value for n in node.body if isinstance(n,ast.AnnAssign)}
        for name in ("country","city","occupation","goals","why_now"):
            field=fields[name]
            defaults=[k.value for k in field.keywords if k.arg=="default"]
            self.assertEqual(len(defaults),1, f"{name} should be optional")
            self.assertEqual(defaults[0].value,"")

    def test_short_submission_saves_and_notifies_without_goal_fields(self):
        tree=ast.parse((ROOT/"app/application.py").read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="receive_foundations_application")
        node.decorator_list=[]
        save=Mock(return_value=9)
        notify=Mock()
        ns=dict(Request=object, FoundationsApplicationSubmission=object,
                _verify_form_token=lambda *a:True,_rate_limit=lambda *a,**k:True,
                _client_ip=lambda r:"test",save_application=save,add_lead_event=Mock(),
                send_foundations_application_notification=notify,
                send_foundations_application_confirmation=Mock(return_value=("suppressed",None)))
        exec(compile(ast.Module(body=[node],type_ignores=[]),"application.py","exec"),ns)
        submission=SimpleNamespace(name="Maya",email="maya@example.com",phone="0000000001",
                                   age_range="45–49",readiness="Ready to start",consent=True,
                                   form_token="test",website="",country="",city="",occupation="",goals="",why_now="")
        self.assertEqual(ns["receive_foundations_application"](None,submission)["application_id"],9)
        saved=save.call_args.kwargs
        self.assertEqual(saved["success_goal"],"")
        self.assertEqual(saved["application_data"]["readiness"],"Ready to start")
        self.assertEqual(notify.call_args.kwargs["readiness"],"Ready to start")
        ns["send_foundations_application_confirmation"].assert_called_once_with(
            recipient_email="maya@example.com",name="Maya",application_id=9)
        self.assertEqual(ns["add_lead_event"].call_args.kwargs["title"],"Foundations acknowledgement suppressed")

    def test_notification_shows_readiness_and_omits_unanswered_questions(self):
        tree=ast.parse((ROOT/"app/email.py").read_text())
        node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="send_foundations_application_notification")
        sender=Mock(return_value="sent")
        ns=dict(APP_BASE_URL="https://example.com",_detail_row=lambda label,value:f"{label}: {value}",
                _email_layout=lambda **kw:kw["body"],send_email=sender)
        exec(compile(ast.Module(body=[node],type_ignores=[]),"email.py","exec"),ns)
        ns["send_foundations_application_notification"](application_id=9,name="Maya",
            email="maya@example.com",phone="0000000001",age_range="45–49",
            goals="",why_now="",readiness="Ready to start")
        sent=sender.call_args.kwargs
        self.assertIn("Readiness: Ready to start",sent["html_content"])
        self.assertNotIn("What she wants to change",sent["text_content"])
        self.assertNotIn("Why now",sent["text_content"])
