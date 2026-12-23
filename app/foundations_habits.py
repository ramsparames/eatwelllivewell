"""Dated Foundations tracking; legacy weekly completions remain untouched."""
from datetime import timedelta
from app.foundations_test_clock import clock_state
from app.database import get_connection, get_foundations_curriculum

def today_ist():
    return clock_state().today

def active_week(weeks, today):
    opened = [w for w in weeks if w["published"] and w["start_date"] <= today]
    return next((w for w in opened if w["start_date"] <= today <= w["end_date"]), opened[-1] if opened else None)

def action_specs(cohort_id, week, client_id=None):
    rules = {"Action 2": ("once", 1), "Action 4": ("weekly", 2), "Action 5": ("once", 1), "Action 6": ("weekly", 1), "Action 7": ("once", 1)}
    specs = [dict(row, frequency=row.get("frequency") or rules.get(row["title"], ("daily", 1))[0], target=row.get("target_count") or rules.get(row["title"], ("daily", 1))[1]) for row in get_foundations_curriculum(cohort_id, week)["active_actions"] if row["title"] != "Action 8" and (row.get("retired_from_week") is None or row["retired_from_week"] > week)]
    if client_id is not None:
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT DISTINCT ON (curriculum_id) * FROM foundations_member_settings
            WHERE cohort_id=%s AND client_id=%s AND effective_week<=%s
            ORDER BY curriculum_id,effective_week DESC""",(cohort_id,client_id,week))
            settings={x["curriculum_id"]:x for x in cur.fetchall()}
        for spec in specs:
            setting=settings.get(spec["id"])
            if setting:
                spec["body"]=setting["instruction"] or spec["body"]
                if spec["frequency"]=="weekly" and setting["target"]:
                    spec["target"]=setting["target"]
    return specs

def logs(cohort_id, client_id=None):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT client_id, curriculum_id, action_date, completed FROM foundations_habit_logs WHERE cohort_id=%s AND (%s::bigint IS NULL OR client_id=%s) ORDER BY action_date", (cohort_id, client_id, client_id))
        return cur.fetchall()

def save_log(cohort_id, client_id, action_id, day, completed):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_habit_logs (client_id,cohort_id,curriculum_id,action_date,completed)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT (client_id,cohort_id,curriculum_id,action_date)
        DO UPDATE SET completed=EXCLUDED.completed,updated_at=NOW()""", (client_id,cohort_id,action_id,day,completed))

def open_next_week(cohort_id, expected_week):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM foundations_cohorts WHERE id=%s FOR UPDATE", (cohort_id,))
        cur.execute("""UPDATE foundations_weeks SET published=TRUE, content_enabled=TRUE,
        actions_enabled=TRUE, group_session_enabled=TRUE, strength_session_enabled=TRUE,
        community_enabled=TRUE, reflection_enabled=TRUE, member_content=COALESCE((SELECT member_content FROM foundations_cohort_resources WHERE cohort_id=%s AND week_number=%s),member_content), updated_at=NOW()
        WHERE cohort_id=%s AND week_number=%s AND week_number=(SELECT COALESCE(MAX(week_number),0)+1 FROM foundations_weeks WHERE cohort_id=%s AND published)""", (cohort_id,expected_week,cohort_id,expected_week,cohort_id))

def dashboard(cohort_id, week, records, today, client_id=None):
    if not week:
        return {"daily": [], "weekly": [], "once": [], "days": [], "done": 0, "total": 0}
    specs=action_specs(cohort_id,week["week_number"],client_id)
    return summarize(specs,week,records,today)

def summarize(specs, week, records, today):
    start,end=week["start_date"],week["end_date"]
    completed={(x["curriculum_id"],x["action_date"]) for x in records if x["completed"]}
    reported={(x["curriculum_id"],x["action_date"]) for x in records}
    result={"daily":[],"weekly":[],"once":[],"days":[],"done":0,"total":0}
    for spec in specs:
        aid=spec["id"]
        dates=sorted(day for ident,day in completed if ident==aid and day<=today)
        within=[day for day in dates if start<=day<=end]
        count=len(within) if spec["frequency"]=="weekly" else int(bool(dates)) if spec["frequency"]=="once" else int(today in dates)
        item=dict(spec,count=count,today_done=today in dates,last_done=dates[-1] if dates else None,history=len(dates),week_count=len(within),day_states=[("done" if (aid,start+timedelta(days=i)) in completed else "not done" if (aid,start+timedelta(days=i)) in reported else "no log") if start+timedelta(days=i)<=today else "future" for i in range((end-start).days+1)])
        result[spec["frequency"]].append(item)
    for i in range((end-start).days+1):
        day=start+timedelta(days=i)
        due=len(result["daily"])
        done=sum((x["id"],day) in completed for x in result["daily"])
        updates=sum((x["id"],day) in reported for x in result["daily"])
        result["days"].append(dict(date=day,due=due,done=done,updates=updates,future=day>today))
    result["done"]=sum(x["today_done"] for x in result["daily"])
    result["total"]=len(result["daily"])
    return result

def add_curriculum_action(cohort_id, week, body, frequency, target):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM foundations_cohorts WHERE id=%s FOR UPDATE",(cohort_id,))
        cur.execute("SELECT COALESCE(MAX(id),0)+1 AS next_id FROM foundations_curriculum WHERE cohort_id=%s",(cohort_id,))
        title = "Custom action " + str(cur.fetchone()["next_id"])
        cur.execute("""INSERT INTO foundations_curriculum (cohort_id,week_number,section,title,body,sort_order,frequency,target_count)
        VALUES (%s,%s,'action',%s,%s,1000,%s,%s)""",(cohort_id,week,title,body,frequency,target))

def retire_curriculum_action(cohort_id, week, action_id):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE foundations_curriculum SET retired_from_week=%s
        WHERE cohort_id=%s AND id=%s AND section='action' AND week_number<=%s
        AND (retired_from_week IS NULL OR retired_from_week>%s)""",(week,cohort_id,action_id,week,week))

def programme_content(cohort_id, week):
    curriculum=get_foundations_curriculum(cohort_id,week)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT member_content FROM foundations_cohort_resources WHERE cohort_id=%s AND week_number=%s",(cohort_id,week))
        resource=cur.fetchone()
        cur.execute("SELECT section,title,body FROM foundations_cohort_teaching WHERE cohort_id=%s AND week_number=%s",(cohort_id,week))
        overrides={(x["section"],x["title"]):x["body"] for x in cur.fetchall()}
    for key in ("group","coaching","strength","milestone"):
        for item in curriculum[key]:
            item["body"]=overrides.get((key,item["title"]),item["body"])
    return curriculum, resource["member_content"] if resource else ""

def save_programme_content(cohort_id,week,member_content,teaching):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_cohort_resources (cohort_id,week_number,member_content)
        VALUES (%s,%s,%s) ON CONFLICT (cohort_id,week_number) DO UPDATE SET member_content=EXCLUDED.member_content,updated_at=NOW()""",(cohort_id,week,member_content))
        for item in teaching:
            cur.execute("""INSERT INTO foundations_cohort_teaching (cohort_id,week_number,section,title,body)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (cohort_id,week_number,section,title) DO UPDATE SET body=EXCLUDED.body""",(cohort_id,week,item["section"],item["title"],item["body"]))

def edit_planned_action(cohort_id,week,action_id,body,frequency,target):
    # For a continuing habit, keep the earlier version and introduce its replacement.
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM foundations_cohorts WHERE id=%s FOR UPDATE",(cohort_id,))
        cur.execute("""SELECT * FROM foundations_curriculum WHERE cohort_id=%s AND id=%s AND section='action'
        AND week_number<=%s AND (retired_from_week IS NULL OR retired_from_week>%s)""",(cohort_id,action_id,week,week))
        old=cur.fetchone()
        if not old:
            return False
        if old["week_number"]==week:
            cur.execute("UPDATE foundations_curriculum SET body=%s,frequency=%s,target_count=%s WHERE id=%s",(body,frequency,target,action_id))
        else:
            cur.execute("UPDATE foundations_curriculum SET retired_from_week=%s WHERE id=%s",(week,action_id))
            cur.execute("""INSERT INTO foundations_curriculum (cohort_id,week_number,section,title,body,sort_order,frequency,target_count)
            VALUES (%s,%s,'action',%s,%s,%s,%s,%s)""",(cohort_id,week,"Revision of "+str(action_id),body,old["sort_order"],frequency,target))
        return True

def save_setting(cohort_id,client_id,action_id,week,instruction,target):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_member_settings (cohort_id,client_id,curriculum_id,effective_week,instruction,target)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (client_id,cohort_id,curriculum_id,effective_week)
        DO UPDATE SET instruction=EXCLUDED.instruction,target=EXCLUDED.target""",(cohort_id,client_id,action_id,week,instruction,target))

def member_note(cohort_id,client_id):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT note FROM foundations_coaching_notes WHERE cohort_id=%s AND client_id=%s",(cohort_id,client_id))
        row=cur.fetchone()
        return row["note"] if row else ""

def save_note(cohort_id,client_id,note):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_coaching_notes (cohort_id,client_id,note) VALUES (%s,%s,%s)
        ON CONFLICT (client_id,cohort_id) DO UPDATE SET note=EXCLUDED.note""",(cohort_id,client_id,note))
