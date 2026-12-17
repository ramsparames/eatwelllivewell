import unittest
from datetime import date
from app.services.personalised_tracking import parse_value, metric_summary, eligible

class PersonalisedTrackingTests(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(parse_value("sleep_score","0"),0)
        self.assertEqual(parse_value("sleep_score","100"),100)
        self.assertIsNone(parse_value("sleep_score",""))
        for key,value in [("sleep_score","101"),("sleep_quality","0"),("sleep_minutes","1441"),("sleep_score","3.5"),("unknown","1")]:
            with self.assertRaises(ValueError):
                parse_value(key,value)
    def test_missing_not_zero(self):
        day=date(2027,1,1)
        self.assertEqual(metric_summary([{"metric":"sleep_score","tracked_on":day,"value":0}],"sleep_score",day,day),{"count":1,"average":0})
        self.assertEqual(metric_summary([],"sleep_score",day,day),{"count":0,"average":None})
    def test_scope(self):
        self.assertTrue(eligible({"program":"Transformation"}))
        self.assertFalse(eligible({"program":"Foundations"}))

if __name__=="__main__":
    unittest.main()
