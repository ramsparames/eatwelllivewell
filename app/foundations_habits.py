"""Dated Foundations tracking; legacy weekly completions remain untouched."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from app.database import get_connection, get_foundations_curriculum

def today_ist():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()

def active_week(weeks, today):
    opened = [w for w in weeks if w["published"] and w["start_date"] <= today]
    return next((w for w in opened if w["start_date"] <= today <= w["end_date"]), opened[-1] if opened else None)

def action_specs(cohort_id, week):
    rules = {"Action 2": ("once", 1), "Action 4": ("weekly", 2), "Action 5": ("once", 1), "Action 6": ("weekly", 1), "Action 7": ("once", 1)}
    return [dict(row, frequency=row.get("frequency") or rules.get(row["title"], ("daily", 1))[0], target=row.get("target_count") or rules.get(row["title"], ("daily", 1))[1]) for row in get_foundations_curriculum(cohort_id, week)["active_actions"] if row["title"] != "Action 8" and (row.get("retired_from_week") is None or row["retired_from_week"] > week)]

def logs(cohort_id, client_id=None):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT client_id, curriculum_id, action_date, completed FROM foundations_habit_logs WHERE cohort_id=%s AND (%s::bigint IS NULL OR client_id=%s) ORDER BY action_date", (cohort_id, client_id, client_id))
        return cur.fetchall()

def save_log(cohort_id, client_id, action_id, day, completed):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_habit_logs (client_id,cohort_id,curriculum_id,action_date,completed)
        VALUES (%s,%s,%s,%s,%s) ON CONFLICT (client_id,cohort_id,curriculum_id,action_date)
        DO UPDATE SET completed=EXCLUDED.completed,updated_at=NOW()""", (client_id,cohort_id,action_id,day,completed))

def open_next_week(cohort_id):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM foundations_cohorts WHERE id=%s FOR UPDATE", (cohort_id,))
        cur.execute("""UPDATE foundations_weeks SET published=TRUE, content_enabled=TRUE,
        actions_enabled=TRUE, group_session_enabled=TRUE, strength_session_enabled=TRUE,
        community_enabled=TRUE, reflection_enabled=TRUE, updated_at=NOW()
        WHERE cohort_id=%s AND week_number=(SELECT COALESCE(MAX(week_number),0)+1 FROM foundations_weeks WHERE cohort_id=%s AND published)""", (cohort_id,cohort_id))

def dashboard(cohort_id, week, records, today):
    if not week:
        return {"daily": [], "weekly": [], "once": [], "days": [], "done": 0, "total": 0}
    specs=action_specs(cohort_id,week["week_number"])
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
        item=dict(spec,count=count,today_done=today in dates,last_done=dates[-1] if dates else None,history=len(dates))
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
