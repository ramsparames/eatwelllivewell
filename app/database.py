import json
import os
import secrets
from typing import Any

import psycopg
from psycopg.rows import dict_row
from datetime import date
from datetime import date, timedelta
from app.foundations_cohorts import is_foundations_application
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL environment variable is not set")


def get_connection():
    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
    )


def create_database() -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS snapshot_submissions (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    answers JSONB NOT NULL,

                    total_score INTEGER NOT NULL,

                    recovery INTEGER NOT NULL,
                    metabolic INTEGER NOT NULL,
                    nutrition INTEGER NOT NULL,
                    behaviour INTEGER NOT NULL,
                    confidence INTEGER NOT NULL,

                    opportunity TEXT NOT NULL,
                    strength TEXT NOT NULL,

                    body_profile TEXT,
                    feeling TEXT,

                    status TEXT NOT NULL DEFAULT 'new',
                    coach_notes TEXT,
                    follow_up_date DATE,
                    
                    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS transformation_applications (
                    id BIGSERIAL PRIMARY KEY,
            
                    snapshot_id BIGINT REFERENCES snapshot_submissions(id)
                        ON DELETE SET NULL,
            
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    age_range TEXT NOT NULL,
            
                    why_now TEXT NOT NULL,
                    tried TEXT NOT NULL,
                    success_goal TEXT NOT NULL,
                    support_needed TEXT NOT NULL,
            
                    consent BOOLEAN NOT NULL DEFAULT FALSE,
            
                    status TEXT NOT NULL DEFAULT 'new',
                    coach_notes TEXT,
            
                    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS lead_events (
                    id BIGSERIAL PRIMARY KEY,
            
                    snapshot_id BIGINT REFERENCES snapshot_submissions(id)
                        ON DELETE CASCADE,
            
                    application_id BIGINT REFERENCES transformation_applications(id)
                        ON DELETE CASCADE,
            
                    event_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    details TEXT,
            
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            
                    CONSTRAINT lead_event_has_owner
                    CHECK (
                        snapshot_id IS NOT NULL
                        OR application_id IS NOT NULL
                    )
                )
                """
            )
            cursor.execute(
                """
                ALTER TABLE transformation_applications
                ADD COLUMN IF NOT EXISTS application_data JSONB
                    NOT NULL DEFAULT '{}'::jsonb
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS transformation_interest_leads (
                    id BIGSERIAL PRIMARY KEY,

                    snapshot_id BIGINT REFERENCES snapshot_submissions(id)
                        ON DELETE SET NULL,

                    name TEXT NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL,
                    age_range TEXT NOT NULL DEFAULT '',
                    occupation TEXT NOT NULL,

                    goals JSONB NOT NULL DEFAULT '[]'::jsonb,
                    frustration TEXT NOT NULL,
                    readiness TEXT NOT NULL,
                    timeline TEXT NOT NULL,
                    why_now TEXT NOT NULL,

                    source TEXT NOT NULL DEFAULT 'direct',

                    status TEXT NOT NULL DEFAULT 'new',
                    coach_notes TEXT,

                    submitted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            cursor.execute(
                """
                ALTER TABLE transformation_interest_leads
                ADD COLUMN IF NOT EXISTS age_range TEXT NOT NULL DEFAULT ''
                """
            )

            cursor.execute(
                """
                ALTER TABLE transformation_interest_leads
                ADD COLUMN IF NOT EXISTS country TEXT NOT NULL DEFAULT ''
                """
            )

            cursor.execute(
                """
                ALTER TABLE transformation_interest_leads
                ADD COLUMN IF NOT EXISTS email TEXT NOT NULL DEFAULT ''
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS transformation_interest_payments (
                    id BIGSERIAL PRIMARY KEY,
                    interest_id BIGINT NOT NULL UNIQUE
                        REFERENCES transformation_interest_leads(id)
                        ON DELETE CASCADE,
                    razorpay_payment_link_id TEXT UNIQUE,
                    payment_url TEXT,
                    reference_id TEXT UNIQUE,
                    status TEXT NOT NULL DEFAULT 'created',
                    amount INTEGER NOT NULL DEFAULT 49900,
                    payment_id TEXT,
                    paid_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS clarity_call_appointments (
                    id BIGSERIAL PRIMARY KEY,
            
                    external_appointment_id TEXT NOT NULL UNIQUE,
                    calendar_id TEXT NOT NULL,
            
                    contact_id TEXT,
                    name TEXT,
                    email TEXT,
                    phone TEXT,
            
                    appointment_status TEXT,
                    title TEXT,
                    meeting_location TEXT,
            
                    start_time TIMESTAMPTZ NOT NULL,
                    end_time TIMESTAMPTZ,
            
                    raw_payload JSONB NOT NULL,
            
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            # Synamate calendar identity:
            # older webhook parsing stored a workflow/trigger id in calendar_id.
            # The real calendar identity lives inside raw_payload["calendar"].
            cursor.execute(
                """
                ALTER TABLE clarity_call_appointments
                ADD COLUMN IF NOT EXISTS calendar_name TEXT
                """
            )

            cursor.execute(
                """
                UPDATE clarity_call_appointments
                SET
                    calendar_id = COALESCE(
                        NULLIF(raw_payload #>> '{calendar,id}', ''),
                        calendar_id
                    ),
                    calendar_name = COALESCE(
                        NULLIF(raw_payload #>> '{calendar,calendarName}', ''),
                        calendar_name
                    ),
                    title = COALESCE(
                        NULLIF(raw_payload #>> '{calendar,title}', ''),
                        title
                    )
                WHERE raw_payload IS NOT NULL
                  AND (
                      NULLIF(raw_payload #>> '{calendar,id}', '') IS NOT NULL
                      OR NULLIF(raw_payload #>> '{calendar,calendarName}', '') IS NOT NULL
                      OR NULLIF(raw_payload #>> '{calendar,title}', '') IS NOT NULL
                  )
                """
            )

            # Some Synamate workflow executions arrive as flattened
            # appointments without the nested raw calendar object. Once at
            # least one real Coaching Call webhook has identified the true
            # calendar ID, classify "Weekly Review" rows against that known
            # calendar identity.
            cursor.execute(
                """
                WITH coaching_calendar AS (
                    SELECT calendar_id
                    FROM clarity_call_appointments
                    WHERE LOWER(COALESCE(calendar_name, '')) =
                          LOWER('Coaching Call with Sushma')
                      AND calendar_id IS NOT NULL
                    ORDER BY updated_at DESC, id DESC
                    LIMIT 1
                )
                UPDATE clarity_call_appointments AS a
                SET
                    calendar_id = c.calendar_id,
                    calendar_name = 'Coaching Call with Sushma',
                    updated_at = NOW()
                FROM coaching_calendar AS c
                WHERE
                    (
                        a.calendar_name IS NULL
                        OR BTRIM(a.calendar_name) = ''
                    )
                    AND LOWER(COALESCE(a.title, '')) LIKE '%%weekly review%%'
                """
            )

            cursor.execute(
                """
                ALTER TABLE snapshot_submissions
                ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'new'
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE snapshot_submissions
                ADD COLUMN IF NOT EXISTS coach_notes TEXT
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE snapshot_submissions
                ADD COLUMN IF NOT EXISTS follow_up_date DATE
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE transformation_applications
                ADD COLUMN IF NOT EXISTS follow_up_date DATE
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS clients (
                    id SERIAL PRIMARY KEY,
            
                    name TEXT NOT NULL,
                    email TEXT,
                    phone TEXT,
            
                    program TEXT
                        NOT NULL DEFAULT 'Transformation',
            
                    status TEXT
                        NOT NULL DEFAULT 'active',
            
                    start_date DATE,
                    end_date DATE,
            
                    primary_goal TEXT,
                    goal_weight_kg NUMERIC(6,2),
            
                    initial_weight_kg NUMERIC(6,2),
            
                    weekly_call_day INTEGER,
                    weekly_call_time TIME,
            
                    timezone TEXT
                        NOT NULL DEFAULT 'Asia/Kolkata',
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW(),
            
                    updated_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_cohorts (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    program TEXT NOT NULL DEFAULT 'foundations',
                    start_date DATE NOT NULL,
                    status TEXT NOT NULL DEFAULT 'upcoming',
                    capacity INTEGER,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_weeks (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    phase TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    start_date DATE NOT NULL,
                    end_date DATE NOT NULL,
                    content_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    actions_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    group_session_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    strength_session_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    community_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    reflection_enabled BOOLEAN NOT NULL DEFAULT FALSE,
                    group_session_title TEXT,
                    group_session_date DATE,
                    group_session_time TIME,
                    group_session_url TEXT,
                    strength_session_title TEXT,
                    strength_session_date DATE,
                    strength_session_time TIME,
                    strength_session_url TEXT,
                    timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
                    published BOOLEAN NOT NULL DEFAULT FALSE,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (cohort_id, week_number)
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_enrollments (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    application_id BIGINT NOT NULL REFERENCES transformation_applications(id) ON DELETE CASCADE,
                    status TEXT NOT NULL DEFAULT 'enrolled',
                    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (cohort_id, application_id)
                )
                """
            )
            cursor.execute(
                """
                ALTER TABLE foundations_enrollments
                ADD COLUMN IF NOT EXISTS client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL
                """
            )
            # Additive operational metadata. Existing enrolments retain all
            # access and history and have unrecorded payment / welcome status.
            cursor.execute("""
                ALTER TABLE foundations_enrollments
                ADD COLUMN IF NOT EXISTS payment_status TEXT NOT NULL DEFAULT 'unrecorded',
                ADD COLUMN IF NOT EXISTS payment_confirmed_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS withdrawn_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS welcome_pending BOOLEAN NOT NULL DEFAULT FALSE
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_welcome_attempts (
                    id BIGSERIAL PRIMARY KEY,
                    enrollment_id BIGINT NOT NULL REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
                    request_key TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'sending',
                    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    finished_at TIMESTAMPTZ,
                    provider_id TEXT
                )
            """)
            # Bounded, pseudonymised access-recovery rate limit across all workers.
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_access_requests (
                    address_key TEXT NOT NULL,
                    ip_key TEXT NOT NULL,
                    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cursor.execute("""CREATE INDEX IF NOT EXISTS foundations_access_requests_time
                ON foundations_access_requests(requested_at)""")
            cursor.execute("""CREATE INDEX IF NOT EXISTS foundations_welcome_attempts_enrollment
                ON foundations_welcome_attempts(enrollment_id, id DESC)""")
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_onboarding (
                    enrollment_id BIGINT NOT NULL REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
                    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    welcome_done BOOLEAN NOT NULL DEFAULT FALSE,
                    routine_done BOOLEAN NOT NULL DEFAULT FALSE,
                    community_done BOOLEAN NOT NULL DEFAULT FALSE,
                    support_done BOOLEAN NOT NULL DEFAULT FALSE,
                    profile_goal TEXT NOT NULL DEFAULT '',
                    profile_routine TEXT NOT NULL DEFAULT '',
                    profile_support TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (enrollment_id, client_id)
                )
                """
            )
            # Preserve legacy links only when the applicant's email maps
            # unambiguously to one client. Unlinked/ambiguous rows require
            # explicit coach enrolment confirmation instead.
            cursor.execute(
                """
                UPDATE foundations_enrollments e
                SET client_id = match.client_id
                FROM (
                    SELECT old.id AS enrollment_id, MIN(c.id) AS client_id
                    FROM foundations_enrollments old
                    JOIN transformation_applications a ON a.id = old.application_id
                    JOIN clients c ON LOWER(c.email) = LOWER(a.email)
                    WHERE old.client_id IS NULL AND old.status = 'enrolled'
                    GROUP BY old.id HAVING COUNT(*) = 1
                ) AS match
                WHERE e.id = match.enrollment_id AND e.client_id IS NULL
                """
            )
            for statement in (
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS phase TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS description TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS title TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS start_date DATE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS end_date DATE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS content_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS actions_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS group_session_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength_session_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS community_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS reflection_enabled BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS published BOOLEAN NOT NULL DEFAULT FALSE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS group_session_title TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS group_session_date DATE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS group_session_time TIME",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS group_session_url TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength_session_title TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength_session_date DATE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength_session_time TIME",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength_session_url TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength2_session_title TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength2_session_date DATE",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength2_session_time TIME",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS strength2_session_url TEXT",
                "ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata'",
            ):
                cursor.execute(statement)

            cursor.execute(
                """
                INSERT INTO foundations_cohorts (
                    name, program, start_date, status, capacity
                )
                VALUES (
                    'NourisHer Foundations — January 2027',
                    'foundations',
                    '2027-01-18',
                    'upcoming',
                    10
                )
                ON CONFLICT (name) DO UPDATE SET
                    start_date = EXCLUDED.start_date,
                    program = EXCLUDED.program,
                    capacity = 10
                """
            )

            cursor.execute(
                """
                UPDATE foundations_weeks w
                SET
                    start_date = c.start_date + ((w.week_number - 1) * INTERVAL '7 days')::interval,
                    end_date = c.start_date + ((w.week_number * 7 - 1) * INTERVAL '1 day')::interval
                FROM foundations_cohorts c
                WHERE w.cohort_id = c.id
                  AND c.name = 'NourisHer Foundations — January 2027'
                  AND (w.start_date IS NULL OR w.end_date IS NULL)
                """
            )

            cursor.execute(
                """
                UPDATE foundations_weeks
                SET description = CASE week_number
                    WHEN 1 THEN 'Understand the NourisHer approach and make the first small changes feel easy to repeat.'
                    WHEN 2 THEN 'Build the core habits with simple, repeatable actions.'
                    WHEN 3 THEN 'Add the next layer without making the week overwhelming.'
                    WHEN 4 THEN 'Make the foundations practical for everyday life.'
                    WHEN 5 THEN 'Keep showing up and strengthen consistency.'
                    WHEN 6 THEN 'Repeat what works before adding more.'
                    WHEN 7 THEN 'Bring the core actions together.'
                    WHEN 8 THEN 'Build your full set of foundational actions.'
                    WHEN 9 THEN 'Adapt the foundations to busy weeks.'
                    WHEN 10 THEN 'Practise your habits around eating out and social life.'
                    WHEN 11 THEN 'Handle travel and changing routines with confidence.'
                    WHEN 12 THEN 'Adapt when stress and poor sleep get in the way.'
                    WHEN 13 THEN 'Keep building independence with your habits.'
                    WHEN 14 THEN 'Build confidence in your own decisions.'
                    WHEN 15 THEN 'Make the habits sustainable for the long term.'
                    WHEN 16 THEN 'Own the habits and continue without constantly starting over.'
                    ELSE COALESCE(description, '')
                END
                WHERE description IS NULL
                """
            )

            cursor.execute(
                """
                UPDATE foundations_weeks
                SET phase = CASE
                    WHEN week_number BETWEEN 1 AND 4 THEN 'Build'
                    WHEN week_number BETWEEN 5 AND 8 THEN 'Practise'
                    WHEN week_number BETWEEN 9 AND 12 THEN 'Adapt'
                    WHEN week_number BETWEEN 13 AND 16 THEN 'Own'
                    ELSE 'Build'
                END
                WHERE phase IS NULL
                """
            )

            cursor.execute(
                """
                INSERT INTO foundations_weeks (
                    cohort_id, week_number, phase, title, description, start_date, end_date
                )
                SELECT
                    c.id,
                    v.week_number,
                    v.phase,
                    v.title,
                    v.description,
                    c.start_date + ((v.week_number - 1) * INTERVAL '7 days')::interval,
                    c.start_date + ((v.week_number * 7 - 1) * INTERVAL '1 day')::interval
                FROM foundations_cohorts c
                CROSS JOIN (
                    VALUES
                        (1, 'Build', 'Start here', 'Understand the NourisHer approach and make the first small changes feel easy to repeat.'),
                        (2, 'Build', 'Build the basics', 'Build the core habits with simple, repeatable actions.'),
                        (3, 'Build', 'Add the next layer', 'Add the next layer without making the week overwhelming.'),
                        (4, 'Build', 'Make it practical', 'Make the foundations practical for everyday life.'),
                        (5, 'Practise', 'Keep showing up', 'Keep showing up and strengthen consistency.'),
                        (6, 'Practise', 'Repeat before adding', 'Repeat what works before adding more.'),
                        (7, 'Practise', 'Build the full set', 'Bring the core actions together.'),
                        (8, 'Practise', 'Your eight actions', 'Build your full set of foundational actions.'),
                        (9, 'Adapt', 'Busy weeks', 'Adapt the foundations to busy weeks.'),
                        (10, 'Adapt', 'Eating out and social life', 'Practise your habits around eating out and social life.'),
                        (11, 'Adapt', 'Travel and changing routines', 'Handle travel and changing routines with confidence.'),
                        (12, 'Adapt', 'Stress and poor sleep', 'Adapt when stress and poor sleep get in the way.'),
                        (13, 'Own', 'Keep building', 'Keep building independence with your habits.'),
                        (14, 'Own', 'Build confidence', 'Build confidence in your own decisions.'),
                        (15, 'Own', 'Make it sustainable', 'Make the habits sustainable for the long term.'),
                        (16, 'Own', 'Own the habits', 'Own the habits and continue without constantly starting over.')
                ) AS v(week_number, phase, title, description)
                WHERE c.name = 'NourisHer Foundations — January 2027'
                ON CONFLICT (cohort_id, week_number) DO NOTHING
                """
            )

            cursor.execute(
                """
                UPDATE foundations_weeks
                SET title = CASE week_number
                    WHEN 1 THEN 'Where am I now?'
                    WHEN 2 THEN 'Protein + movement'
                    WHEN 3 THEN 'Build the plate'
                    WHEN 4 THEN 'Understand your eating patterns'
                    WHEN 5 THEN 'Stop reacting, start planning'
                    WHEN 6 THEN 'Stop starting over'
                    WHEN 7 THEN 'Healthy eating in real life'
                    WHEN 8 THEN 'Midpoint reset'
                    WHEN 9 THEN 'Busy weeks'
                    WHEN 10 THEN 'Sleep + recovery'
                    WHEN 11 THEN 'Stress + emotional eating'
                    WHEN 12 THEN 'The changing body after 40'
                    WHEN 13 THEN 'Build your NourisHer system'
                    WHEN 14 THEN 'Reset, don''t restart'
                    WHEN 15 THEN 'Independence'
                    WHEN 16 THEN 'Graduation'
                    ELSE title
                END
                WHERE cohort_id = (
                    SELECT id FROM foundations_cohorts
                    WHERE name = 'NourisHer Foundations — January 2027'
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_action_completions (
                    id BIGSERIAL PRIMARY KEY,
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    curriculum_id BIGINT NOT NULL,
                    completed BOOLEAN NOT NULL DEFAULT TRUE,
                    completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (client_id, cohort_id, week_number, curriculum_id)
                )
                """
            )

            cursor.execute(
                """
                ALTER TABLE foundations_action_completions
                DROP CONSTRAINT IF EXISTS foundations_action_completions_client_id_curriculum_id_key
                """
            )
            cursor.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS foundations_action_completions_week_key
                ON foundations_action_completions (client_id, cohort_id, week_number, curriculum_id)
                """
            )
            cursor.execute(
                """
                ALTER TABLE foundations_weeks ADD COLUMN IF NOT EXISTS member_content TEXT NOT NULL DEFAULT ''
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_habit_logs (
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    curriculum_id BIGINT NOT NULL,
                    action_date DATE NOT NULL,
                    completed BOOLEAN NOT NULL DEFAULT TRUE,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (client_id, cohort_id, curriculum_id, action_date)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_member_settings (
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    curriculum_id BIGINT NOT NULL,
                    effective_week INTEGER NOT NULL,
                    instruction TEXT NOT NULL DEFAULT '',
                    target INTEGER CHECK (target BETWEEN 1 AND 7),
                    PRIMARY KEY (client_id,cohort_id,curriculum_id,effective_week)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_coaching_notes (
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    note TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (client_id,cohort_id)
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_migrations (name TEXT PRIMARY KEY)
                """
            )
            cursor.execute(
                """
                WITH applied AS (
                    INSERT INTO foundations_migrations(name) VALUES ('initial_unopen_weeks_1_2_v1')
                    ON CONFLICT DO NOTHING RETURNING name
                )
                UPDATE foundations_weeks SET published=FALSE
                WHERE week_number IN (1,2) AND cohort_id=(SELECT id FROM foundations_cohorts WHERE name='NourisHer Foundations — January 2027')
                  AND EXISTS (SELECT 1 FROM applied)
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_community_posts (
                    id BIGSERIAL PRIMARY KEY,
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER,
                    body TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_private_messages (
                    id BIGSERIAL PRIMARY KEY,
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    sender_type TEXT NOT NULL CHECK (sender_type IN ('member','coach')),
                    body TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_reflections (
                    id BIGSERIAL PRIMARY KEY,
                    client_id BIGINT NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    reflection TEXT NOT NULL DEFAULT '',
                    coach_comment TEXT,
                    submitted_at TIMESTAMPTZ,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (client_id, cohort_id, week_number)
                )
                """
            )

            for statement in (
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS client_id BIGINT",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS cohort_id BIGINT",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS week_number INTEGER",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS reflection TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS coach_comment TEXT",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ",
                "ALTER TABLE foundations_reflections ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
            ):
                cursor.execute(statement)

            for statement in (
                "ALTER TABLE foundations_community_posts ADD COLUMN IF NOT EXISTS client_id BIGINT",
                "ALTER TABLE foundations_community_posts ADD COLUMN IF NOT EXISTS cohort_id BIGINT",
                "ALTER TABLE foundations_community_posts ADD COLUMN IF NOT EXISTS week_number INTEGER",
                "ALTER TABLE foundations_community_posts ADD COLUMN IF NOT EXISTS body TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE foundations_community_posts ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                "ALTER TABLE foundations_private_messages ADD COLUMN IF NOT EXISTS client_id BIGINT",
                "ALTER TABLE foundations_private_messages ADD COLUMN IF NOT EXISTS cohort_id BIGINT",
                "ALTER TABLE foundations_private_messages ADD COLUMN IF NOT EXISTS sender_type TEXT NOT NULL DEFAULT 'member'",
                "ALTER TABLE foundations_private_messages ADD COLUMN IF NOT EXISTS body TEXT NOT NULL DEFAULT ''",
                "ALTER TABLE foundations_private_messages ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS client_id BIGINT",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS cohort_id BIGINT",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS week_number INTEGER",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS curriculum_id BIGINT",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS completed BOOLEAN NOT NULL DEFAULT TRUE",
                "ALTER TABLE foundations_action_completions ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
            ):
                cursor.execute(statement)

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_curriculum (
                    id BIGSERIAL PRIMARY KEY,
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id) ON DELETE CASCADE,
                    week_number INTEGER NOT NULL,
                    section TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (cohort_id, week_number, section, title)
                )
                """
            )

            cursor.execute(
                """
                ALTER TABLE foundations_curriculum ADD COLUMN IF NOT EXISTS frequency TEXT
                """
            )
            cursor.execute(
                """
                ALTER TABLE foundations_curriculum ADD COLUMN IF NOT EXISTS target_count INTEGER
                """
            )
            cursor.execute(
                """
                ALTER TABLE foundations_curriculum ADD COLUMN IF NOT EXISTS retired_from_week INTEGER
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_programme_resources (
                    week_number INTEGER PRIMARY KEY CHECK (week_number BETWEEN 1 AND 16),
                    member_content TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS foundations_programme_teaching (
                    week_number INTEGER NOT NULL CHECK (week_number BETWEEN 1 AND 16),
                    section TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (week_number, section, title)
                )
                """
            )
            cursor.execute(
                """
                INSERT INTO foundations_programme_resources (week_number,member_content)
                SELECT week_number,member_content FROM foundations_weeks
                WHERE cohort_id=(SELECT id FROM foundations_cohorts WHERE name='NourisHer Foundations — January 2027')
                ON CONFLICT (week_number) DO NOTHING
                """
            )
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_cohort_resources (
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id),
                    week_number INTEGER NOT NULL CHECK (week_number BETWEEN 1 AND 16),
                    member_content TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (cohort_id,week_number)
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_cohort_teaching (
                    cohort_id BIGINT NOT NULL REFERENCES foundations_cohorts(id),
                    week_number INTEGER NOT NULL CHECK (week_number BETWEEN 1 AND 16),
                    section TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (cohort_id,week_number,section,title)
                )
            """)
            cursor.execute("""
                INSERT INTO foundations_cohort_resources (cohort_id,week_number,member_content)
                SELECT c.id,r.week_number,r.member_content FROM foundations_cohorts c
                CROSS JOIN foundations_programme_resources r
                WHERE c.name='NourisHer Foundations — January 2027' ON CONFLICT DO NOTHING
            """)
            cursor.execute("""
                INSERT INTO foundations_cohort_teaching (cohort_id,week_number,section,title,body)
                SELECT c.id,t.week_number,t.section,t.title,t.body FROM foundations_cohorts c
                CROSS JOIN foundations_programme_teaching t
                WHERE c.name='NourisHer Foundations — January 2027' ON CONFLICT DO NOTHING
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS foundations_graduations (
                    enrollment_id BIGINT PRIMARY KEY REFERENCES foundations_enrollments(id) ON DELETE CASCADE,
                    reflection JSONB NOT NULL DEFAULT '{}'::jsonb,
                    coach_message TEXT NOT NULL DEFAULT '',
                    reflected_at TIMESTAMPTZ, reviewed_at TIMESTAMPTZ
                )
            """)
            cursor.execute("""
                ALTER TABLE foundations_graduations
                ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ,
                ADD COLUMN IF NOT EXISTS reflection_revision BIGINT NOT NULL DEFAULT 0
            """)
            # Existing saved final reflections become submitted once, without
            # changing their answers or coach feedback. Never re-lock reopened drafts.
            cursor.execute("""
                WITH applied AS (
                    INSERT INTO foundations_migrations(name)
                    VALUES ('graduation_reflection_submission_v1')
                    ON CONFLICT DO NOTHING RETURNING name
                )
                UPDATE foundations_graduations SET submitted_at=reflected_at
                WHERE reflected_at IS NOT NULL AND submitted_at IS NULL
                  AND EXISTS (SELECT 1 FROM applied)
            """)

            cursor.execute(
                """
                INSERT INTO foundations_curriculum
                    (cohort_id, week_number, section, title, body, sort_order)
                SELECT
                    c.id, v.week_number, v.section, v.title, v.body, v.sort_order
                FROM foundations_cohorts c
                CROSS JOIN (
                    VALUES
                    (1,'group','What changes after 40?','Why what worked in your 20s and 30s may not work now\nNourishment vs dieting\nMovement vs exercise\nStrength vs simply burning calories\nWhy consistency matters more than intensity\nIntroduction to the NourisHer method',10),
                    (1,'strength','Strength Foundations 1','Squat\nHinge\nPush\nPull\nCore',20),
                    (1,'coaching','Baseline + goals','Understand:\nCurrent eating\nMovement\nStrength\nSleep\nStress\nGoals\nLifestyle\nBarriers',30),
                    (1,'action','Action 1','Build a protein-rich breakfast',40),
                    (1,'action','Action 2','Establish an individual movement baseline',50),
                    (1,'action','Movement practice','Complete your personal daily movement goal',55),

                    (2,'group','Why protein + movement matter','Why protein matters after 40\nIndian protein sources\nVegetarian and non-vegetarian options\nWhy muscle matters\nWhy movement isn''t just about weight loss',10),
                    (2,'strength','Strength Foundations','Continue Strength Foundations.',20),
                    (2,'coaching','Review Actions 1 and 2','What made these easier or harder to do?',30),

                    (3,'group','Build the plate','Protein\nVegetables\nCarbohydrates\nFats\nPortions\nRice and roti\nBuilding meals rather than following a diet chart',10),
                    (3,'strength','Strength Foundations 2','Strength Foundations 2.',20),
                    (3,'action','Action 3','Protein + vegetables at one main meal',30),
                    (3,'action','Action 4','Two strength sessions per week',40),

                    (4,'group','Understand your eating patterns','Hunger\nFullness\nMeal timing\nSnacking\nCravings\nAfternoon/evening eating\nEmotional vs physical hunger',10),
                    (4,'coaching','Review the first four actions','What''s actually getting in your way?',20),
                    (4,'milestone','End of BUILD','I understand what a healthy day looks like for me.',30),

                    (5,'group','Stop reacting, start planning','The snack problem.\nInstead of: "Don''t snack."\nTeach: "What should I do when I''m genuinely hungry at 4pm?"',10),
                    (5,'action','Action 5','Create a personal snack strategy',20),
                    (5,'action','Action 6','10–15 minute weekly planning ritual',30),
                    (5,'coaching','Identify the actual snack trigger','Hunger?\nBoredom?\nStress?\nHabit?\nLack of planning?',40),

                    (6,'group','Stop starting over','All-or-nothing thinking\nPerfectionism\nGuilt\n"I''ve ruined the day"\n"I''ll start Monday"\nMinimum viable action\nProgress over perfection',10),
                    (6,'strength','Progressive strength session','Progressive strength session.',20),
                    (6,'coaching','Identify the all-or-nothing pattern','Identify each woman''s specific all-or-nothing pattern.',30),

                    (7,'group','Healthy eating in real life','Restaurants\nWeddings\nBirthdays\nFamily meals\nTravel\nFestivals\nEating with children\nSocial occasions',10),
                    (7,'action','Action 7','One personalised real-life eating strategy.\nExample: "I will choose my protein first when eating out."\nExample: "I will enjoy wedding food without turning the entire day into a free-for-all."',20),

                    (8,'group','Midpoint reset','What''s working?\nWhat''s easier?\nWhat isn''t working?\nWhich habits are becoming automatic?\nWhat needs changing?',10),
                    (8,'action','Action 8','Weekly reflection\nWhat worked?\nWhat didn''t?\nWhat will I do differently next week?',20),
                    (8,'milestone','Your 8 NourisHer actions','Each woman now has her 8 NOURISHER ACTIONS. And we stop adding new habits.',30),

                    (9,'group','Busy weeks','IDEAL → NORMAL → MINIMUM\nStrength: Ideal = 3 sessions\nNormal = 2 sessions\nMinimum = 10 minutes\nYour habits need to survive your life.',10),

                    (10,'group','Sleep + recovery','Basic education around:\nSleep routine\nRecovery\nEnergy\nWhy poor sleep can affect food choices\nCreating a realistic wind-down routine',10),

                    (11,'group','Stress + emotional eating','TRIGGER → BEHAVIOUR → RESPONSE\nPause\nBreathe\nWalk\nChange environment\nJournal\nDelay the decision\nReach out',10),
                    (11,'coaching','Foundations focus','Awareness + one practical strategy.',20),

                    (12,'group','The changing body after 40','Perimenopause\nMenopause\nMuscle\nBone health\nBody composition\nEnergy\nAppetite\nSleep\nStrength\n"Your body has changed. Your strategy may need to change too."\nNot: "Everything is because of hormones."',10),

                    (13,'group','Build your NourisHer system','MY 8 HABITS\nAutomatic?\nInconsistent?\nMost important?\nMost difficult?',10),
                    (13,'coaching','Personal non-negotiables','Turn these into her personal non-negotiables.',20),

                    (14,'group','Reset, don''t restart','Travel\nWeddings\nIllness\nHolidays\nBusy work periods\nMissed workouts\nWeight fluctuations\nReturn to your habits without punishment.',10),

                    (15,'group','Independence','If Sushma wasn''t checking on me next week, would I know what to do?\nBuild her meals?\nManage protein?\nPlan movement?\nStrength train?\nHandle eating out?\nRecover from a difficult week?\nNotice when she''s slipping?\nReset?',10),
                    (15,'milestone','The programme has worked','If yes: The programme has worked.',20),

                    (16,'group','Graduation — Your NourisHer Personal Playbook','My 8 non-negotiables\nMy go-to meals\nMy protein sources\nMy movement routine\nMy strength routine\nMy busy-week strategy\nMy travel strategy\nMy reset plan\nMy warning signs\nMy next 90-day plan',10),
                    (16,'milestone','Leave with your own system','She doesn''t simply finish the programme. She leaves with her own system.',20)
                ) AS v(week_number, section, title, body, sort_order)
                WHERE c.name = 'NourisHer Foundations — January 2027'
                ON CONFLICT (cohort_id, week_number, section, title) DO NOTHING
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS client_weekly_checkins (
                    id SERIAL PRIMARY KEY,
            
                    client_id INTEGER NOT NULL
                        REFERENCES clients(id)
                        ON DELETE CASCADE,
            
                    week_number INTEGER,
            
                    call_date DATE NOT NULL,
            
                    weight_kg NUMERIC(6,2),
            
                    stress_score INTEGER,
                    mood_score INTEGER,
            
                    next_call_date DATE,
                    next_call_time TIME,
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW(),
            
                    updated_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS client_action_plans (
                    id SERIAL PRIMARY KEY,
            
                    client_id INTEGER NOT NULL
                        REFERENCES clients(id)
                        ON DELETE CASCADE,
            
                    checkin_id INTEGER
                        REFERENCES client_weekly_checkins(id)
                        ON DELETE SET NULL,
            
                    action_name TEXT NOT NULL,
            
                    target_count INTEGER,
            
                    target_unit TEXT,
            
                    start_date DATE NOT NULL,
            
                    end_date DATE,
            
                    status TEXT
                        NOT NULL DEFAULT 'active',
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW()
                )
                """
            )
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS client_daily_tracking (
                    id SERIAL PRIMARY KEY,
            
                    client_id INTEGER NOT NULL
                        REFERENCES clients(id)
                        ON DELETE CASCADE,
            
                    tracked_on DATE NOT NULL,
            
                    protein BOOLEAN,
                    water BOOLEAN,
            
                    steps INTEGER,
            
                    strength_training BOOLEAN,
            
                    stress_score INTEGER,
                    mood_score INTEGER,
            
                    weight_kg NUMERIC(6,2),
            
                    note TEXT,
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW(),
            
                    updated_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW(),
            
                    UNIQUE(client_id, tracked_on)
                )
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS client_intakes (
                    id SERIAL PRIMARY KEY,
            
                    client_id INTEGER NOT NULL UNIQUE
                        REFERENCES clients(id)
                        ON DELETE CASCADE,
            
                    intake_date DATE NOT NULL,
            
                    current_situation TEXT,
                    primary_goal TEXT,
                    secondary_goals TEXT,
            
                    goal_weight_kg NUMERIC(6,2),
            
                    coach_focus TEXT,
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW(),
            
                    updated_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW()
                )
                """
            )
            
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS client_measurements (
                    id SERIAL PRIMARY KEY,
            
                    client_id INTEGER NOT NULL
                        REFERENCES clients(id)
                        ON DELETE CASCADE,
            
                    checkin_id INTEGER
                        REFERENCES client_weekly_checkins(id)
                        ON DELETE SET NULL,
            
                    measured_on DATE NOT NULL,
            
                    weight_kg NUMERIC(6,2),
            
                    upper_arm NUMERIC(7,2),
                    chest NUMERIC(7,2),
                    waist NUMERIC(7,2),
                    lower_abdomen NUMERIC(7,2),
                    hip NUMERIC(7,2),
                    thigh NUMERIC(7,2),
            
                    measurement_unit TEXT
                        NOT NULL DEFAULT 'inches',
            
                    created_at TIMESTAMPTZ
                        NOT NULL DEFAULT NOW()
                )
                """
            )
                
            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS wins TEXT
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS struggles TEXT
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS improvements_needed TEXT
                """
            )
            
            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS coach_support TEXT
                """
            )

            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS client_feedback TEXT
                """
            )

            cursor.execute(
                """
                ALTER TABLE client_weekly_checkins
                ADD COLUMN IF NOT EXISTS private_coach_note TEXT
                """
            )

            cursor.execute(
                """
                ALTER TABLE client_measurements
                ADD COLUMN IF NOT EXISTS checkin_id INTEGER
                REFERENCES client_weekly_checkins(id)
                ON DELETE SET NULL
                """
            )
            
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_weekly_checkins_client_date
                ON client_weekly_checkins(
                    client_id,
                    call_date DESC
                )
                """
            )
            
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_action_plans_client
                ON client_action_plans(client_id)
                """
            )
            
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_daily_tracking_client_date
                ON client_daily_tracking(
                    client_id,
                    tracked_on DESC
                )
                """
            )
            
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_weekly_checkins_next_call
                ON client_weekly_checkins(
                    next_call_date
                )
                """
            )

            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_client_measurements_client_date
                ON client_measurements(
                    client_id,
                    measured_on DESC
                )
                """
            )
            
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS
                idx_client_intakes_client
                ON client_intakes(client_id)
                """
            )
            

def save_snapshot(
    name: str,
    phone: str,
    answers: dict[str, str],
    result: dict[str, Any],
) -> int:
    dimensions = result["dimensions"]

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO snapshot_submissions (
                    name,
                    phone,
                    answers,

                    total_score,

                    recovery,
                    metabolic,
                    nutrition,
                    behaviour,
                    confidence,

                    opportunity,
                    strength,

                    body_profile,
                    feeling
                )
                VALUES (
                    %s, %s, %s,
                    %s,
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    %s, %s
                )
                RETURNING id
                """,
                (
                    name,
                    phone,
                    json.dumps(answers),

                    result["total"],

                    dimensions["recovery"],
                    dimensions["metabolic"],
                    dimensions["nutrition"],
                    dimensions["behaviour"],
                    dimensions["confidence"],

                    result["opportunity"],
                    result["strength"],

                    result.get("bodyProfile"),
                    result.get("feeling"),
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError("Snapshot could not be saved")

            return int(row["id"])


def get_all_leads() -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    s.id AS snapshot_id,
                    s.name,
                    s.phone,
                    s.total_score,
                    s.opportunity,
                    s.strength,
                    s.status,
                    s.follow_up_date,
                    s.coach_notes,
                    s.submitted_at AS assessment_submitted_at,

                    a.id AS application_id,
                    a.interest_id,
                    a.application_data,
                    a.email,
                    a.age_range,
                    a.status,
                    a.submitted_at AS application_submitted_at,

                    CASE
                        WHEN a.id IS NOT NULL
                         AND COALESCE(a.application_data->>'form_type', '') <> 'event_lead'
                        THEN TRUE
                        ELSE FALSE
                    END AS has_application

                FROM snapshot_submissions AS s

                LEFT JOIN LATERAL (
                    SELECT *
                    FROM transformation_applications
                    WHERE snapshot_id = s.id
                    ORDER BY submitted_at DESC
                    LIMIT 1
                ) AS a ON TRUE

                ORDER BY
                    COALESCE(
                        a.submitted_at,
                        s.submitted_at
                    ) DESC
                """
            )

            assessment_leads = cursor.fetchall()

            cursor.execute(
                """
                SELECT
                    NULL::BIGINT AS snapshot_id,
                    a.name,
                    a.phone,
                    NULL::INTEGER AS total_score,
                    NULL::TEXT AS opportunity,
                    NULL::TEXT AS strength,
                    a.status,
                    a.follow_up_date,
                    a.coach_notes,            
                    NULL::TIMESTAMPTZ AS assessment_submitted_at,

                    a.id AS application_id,
                    a.interest_id,
                    a.application_data,
                    a.email,
                    a.age_range,
                    a.status AS application_status,
                    a.follow_up_date AS application_follow_up_date,
                    a.submitted_at AS application_submitted_at,

                    CASE
                        WHEN COALESCE(a.application_data->>'form_type', '') = 'event_lead'
                        THEN FALSE
                        ELSE TRUE
                    END AS has_application

                FROM transformation_applications AS a

                WHERE a.snapshot_id IS NULL
                  AND a.interest_id IS NULL

                ORDER BY a.submitted_at DESC
                """
            )

            application_only_leads = cursor.fetchall()

            combined = assessment_leads + application_only_leads

            combined.sort(
                key=lambda lead:
                    lead["application_submitted_at"]
                    or lead["assessment_submitted_at"],
                reverse=True,
            )

            return combined

def get_lead_profile(
    snapshot_id: int | None = None,
    application_id: int | None = None,
) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:

            if snapshot_id is not None:
                cursor.execute(
                    """
                    SELECT
                        s.*,

                        a.id AS application_id,
                        a.email,
                        a.age_range,
                        a.why_now,
                        a.tried,
                        a.success_goal,
                        a.support_needed,
                        a.consent,
                        a.status AS application_status,
                        a.coach_notes AS application_coach_notes,
                        a.follow_up_date AS application_follow_up_date,
                        a.submitted_at AS application_submitted_at,
                        a.updated_at AS application_updated_at,
                        a.application_data

                    FROM snapshot_submissions AS s

                    LEFT JOIN LATERAL (
                        SELECT *
                        FROM transformation_applications
                        WHERE snapshot_id = s.id
                        ORDER BY submitted_at DESC
                        LIMIT 1
                    ) AS a ON TRUE

                    WHERE s.id = %s
                    """,
                    (snapshot_id,),
                )

                return cursor.fetchone()

            if application_id is not None:
                cursor.execute(
                    """
                    SELECT
                        s.*,
                    
                        a.id AS application_id,
                        a.name AS application_name,
                        a.email,
                        a.phone AS application_phone,
                        a.age_range,
                        a.why_now,
                        a.tried,
                        a.success_goal,
                        a.support_needed,
                        a.consent,
                        a.status,
                        a.coach_notes,
                        a.follow_up_date,
                        a.submitted_at AS application_submitted_at,
                        a.updated_at AS application_updated_at,
                        a.application_data

                    FROM transformation_applications AS a

                    LEFT JOIN snapshot_submissions AS s
                        ON s.id = a.snapshot_id

                    WHERE a.id = %s
                    """,
                    (application_id,),
                )

                row = cursor.fetchone()

                if row and row.get("id") is None:
                    row["name"] = row["application_name"]
                    row["phone"] = row["application_phone"]

                return row

            return None

def get_lead_by_id(lead_id: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM snapshot_submissions
                WHERE id = %s
                """,
                (lead_id,),
            )

            return cursor.fetchone()
def save_transformation_interest(
    *,
    snapshot_id: int | None,
    name: str,
    email: str,
    phone: str,
    country: str,
    age_range: str,
    occupation: str,
    goals: list[str],
    frustration: str,
    readiness: str,
    timeline: str,
    why_now: str,
    source: str,
) -> int:
    with get_connection() as connection:
        with connection.cursor() as cursor:

            linked_snapshot_id = snapshot_id

            # Preserve the exact assessment relationship when valid.
            if linked_snapshot_id is not None:
                cursor.execute(
                    """
                    SELECT id
                    FROM snapshot_submissions
                    WHERE id = %s
                    """,
                    (linked_snapshot_id,),
                )

                if cursor.fetchone() is None:
                    linked_snapshot_id = None

            # If the browser did not provide a valid assessment ID,
            # try the latest assessment for the same phone number.
            if linked_snapshot_id is None:
                cursor.execute(
                    """
                    SELECT id
                    FROM snapshot_submissions
                    WHERE phone = %s
                    ORDER BY submitted_at DESC
                    LIMIT 1
                    """,
                    (phone,),
                )

                snapshot = cursor.fetchone()

                if snapshot:
                    linked_snapshot_id = snapshot["id"]

            cursor.execute(
                """
                INSERT INTO transformation_interest_leads (
                    snapshot_id,
                    name,
                    email,
                    phone,
                    country,
                    age_range,
                    occupation,
                    goals,
                    frustration,
                    readiness,
                    timeline,
                    why_now,
                    source,
                    status
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s::jsonb,
                    %s, %s, %s, %s, %s, 'pending'
                )
                RETURNING id
                """,
                (
                    linked_snapshot_id,
                    name,
                    email,
                    phone,
                    country,
                    age_range,
                    occupation,
                    json.dumps(goals),
                    frustration,
                    readiness,
                    timeline,
                    why_now,
                    source,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Transformation interest enquiry could not be saved"
                )

            return int(row["id"])





def _ensure_interest_application_link_column() -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                ALTER TABLE transformation_applications
                ADD COLUMN IF NOT EXISTS interest_id BIGINT
                    REFERENCES transformation_interest_leads(id)
                    ON DELETE SET NULL
                """
            )
        connection.commit()

def save_application(
    *,
    snapshot_id: int | None,
    name: str,
    email: str,
    phone: str,
    age_range: str,
    why_now: str,
    tried: str,
    success_goal: str,
    support_needed: str,
    consent: bool,
    application_data: dict[str, Any] | None = None,
    interest_id: int | None = None,
) -> int:
    _ensure_interest_application_link_column()

    with get_connection() as connection:
        with connection.cursor() as cursor:
            linked_snapshot_id = snapshot_id

            # First preference:
            # use the exact assessment ID sent from the browser.
            if linked_snapshot_id is not None:
                cursor.execute(
                    """
                    SELECT id
                    FROM snapshot_submissions
                    WHERE id = %s
                    """,
                    (linked_snapshot_id,),
                )

                if cursor.fetchone() is None:
                    linked_snapshot_id = None

            # Fallback:
            # if there is no valid assessment ID, match by phone.
            if linked_snapshot_id is None:
                cursor.execute(
                    """
                    SELECT id
                    FROM snapshot_submissions
                    WHERE phone = %s
                    ORDER BY submitted_at DESC
                    LIMIT 1
                    """,
                    (phone,),
                )

                snapshot = cursor.fetchone()

                if snapshot:
                    linked_snapshot_id = snapshot["id"]

            cursor.execute(
                """
                INSERT INTO transformation_applications (
                    snapshot_id,
                    interest_id,
                    name,
                    email,
                    phone,
                    age_range,
                    why_now,
                    tried,
                    success_goal,
                    support_needed,
                    consent,
                    application_data
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s
                )
                RETURNING id
                """,
                (
                    linked_snapshot_id,
                    interest_id,
                    name,
                    email,
                    phone,
                    age_range,
                    why_now,
                    tried,
                    success_goal,
                    support_needed,
                    consent,
                    json.dumps(application_data or {}),
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Transformation application could not be saved"
                )

            return int(row["id"])
def get_all_applications() -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    a.id,
                    a.snapshot_id,
                    a.name,
                    a.email,
                    a.phone,
                    a.age_range,
                    a.status,
                    a.submitted_at,

                    s.total_score,
                    s.opportunity,
                    s.strength
                FROM transformation_applications AS a
                LEFT JOIN snapshot_submissions AS s
                    ON s.id = a.snapshot_id
                ORDER BY a.submitted_at DESC
                """
            )

            return cursor.fetchall()


def get_application_by_id(
    application_id: int,
) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    a.*,

                    s.total_score,
                    s.recovery,
                    s.metabolic,
                    s.nutrition,
                    s.behaviour,
                    s.confidence,
                    s.opportunity,
                    s.strength,
                    s.body_profile,
                    s.feeling,
                    s.answers AS assessment_answers
                FROM transformation_applications AS a
                LEFT JOIN snapshot_submissions AS s
                    ON s.id = a.snapshot_id
                WHERE a.id = %s
                """,
                (application_id,),
            )

            return cursor.fetchone()
def get_foundations_cohort(cohort_name: str | None = None) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if cohort_name:
                cursor.execute(
                    """
                    SELECT
                        c.*,
                        COUNT(e.id) AS enrolled_count
                    FROM foundations_cohorts AS c
                    LEFT JOIN foundations_enrollments AS e
                        ON e.cohort_id = c.id
                        AND e.status = 'enrolled'
                    WHERE c.name = %s
                    GROUP BY c.id
                    """,
                    (cohort_name,),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        c.*,
                        COUNT(e.id) AS enrolled_count
                    FROM foundations_cohorts AS c
                    LEFT JOIN foundations_enrollments AS e
                        ON e.cohort_id = c.id
                        AND e.status = 'enrolled'
                    GROUP BY c.id
                    ORDER BY c.start_date ASC
                    LIMIT 1
                    """
                )
            return cursor.fetchone()


def get_foundations_weeks(cohort_id: int) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM foundations_weeks
                WHERE cohort_id = %s
                ORDER BY week_number ASC
                """,
                (cohort_id,),
            )
            return cursor.fetchall()


def get_foundations_week(cohort_id: int, week_number: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM foundations_weeks
                WHERE cohort_id = %s AND week_number = %s
                """,
                (cohort_id, week_number),
            )
            return cursor.fetchone()


def update_foundations_week(
    cohort_id: int,
    week_number: int,
    content_enabled: bool,
    actions_enabled: bool,
    group_session_enabled: bool,
    strength_session_enabled: bool,
    community_enabled: bool,
    reflection_enabled: bool,
    published: bool,
    group_session_title: str | None = None,
    group_session_date: str | None = None,
    group_session_time: str | None = None,
    group_session_url: str | None = None,
    strength_session_title: str | None = None,
    strength_session_date: str | None = None,
    strength_session_time: str | None = None,
    strength_session_url: str | None = None,
    member_content: str = '',
) -> bool:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE foundations_weeks
                SET
                    content_enabled = %s,
                    actions_enabled = %s,
                    group_session_enabled = %s,
                    strength_session_enabled = %s,
                    community_enabled = %s,
                    reflection_enabled = %s,
                    group_session_title = %s,
                    group_session_date = NULLIF(%s, '')::date,
                    group_session_time = NULLIF(%s, '')::time,
                    group_session_url = %s,
                    strength_session_title = %s,
                    strength_session_date = NULLIF(%s, '')::date,
                    strength_session_time = NULLIF(%s, '')::time,
                    strength_session_url = %s,
                    member_content = %s,
                    published = %s,
                    updated_at = NOW()
                WHERE cohort_id = %s AND week_number = %s
                """,
                (
                    content_enabled,
                    actions_enabled,
                    group_session_enabled,
                    strength_session_enabled,
                    community_enabled,
                    reflection_enabled,
                    group_session_title,
                    group_session_date or "",
                    group_session_time or "",
                    group_session_url,
                    strength_session_title,
                    strength_session_date or "",
                    strength_session_time or "",
                    strength_session_url,
                    member_content,
                    published,
                    cohort_id,
                    week_number,
                ),
            )
            return cursor.rowcount == 1




def get_foundations_curriculum(
    cohort_id: int,
    week_number: int,
) -> dict[str, list[dict[str, Any]]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM foundations_curriculum
                WHERE cohort_id = %s
                  AND week_number <= %s
                ORDER BY week_number ASC, sort_order ASC, id ASC
                """,
                (cohort_id, week_number),
            )
            rows = cursor.fetchall()

    current = {"group": [], "strength": [], "coaching": [], "action": [], "milestone": []}
    active_actions = []
    for row in rows:
        if row["week_number"] == week_number:
            current.setdefault(row["section"], []).append(row)
        if row["section"] == "action":
            active_actions.append(row)

    current["active_actions"] = active_actions
    return current



def get_foundations_action_state(client_id: int, cohort_id: int, week_number: int) -> dict[int, bool]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT curriculum_id, completed
                FROM foundations_action_completions
                WHERE client_id = %s AND cohort_id = %s AND week_number = %s
                """,
                (client_id, cohort_id, week_number),
            )
            return {row["curriculum_id"]: row["completed"] for row in cursor.fetchall()}


def set_foundations_action_completion(client_id: int, cohort_id: int, week_number: int, curriculum_id: int, completed: bool) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            if completed:
                cursor.execute(
                    """
                    INSERT INTO foundations_action_completions
                        (client_id, cohort_id, week_number, curriculum_id, completed)
                    VALUES (%s,%s,%s,%s,TRUE)
                    ON CONFLICT (client_id, cohort_id, week_number, curriculum_id) DO UPDATE
                    SET completed = TRUE, completed_at = NOW()
                    """,
                    (client_id, cohort_id, week_number, curriculum_id),
                )
            else:
                cursor.execute(
                    """
                    DELETE FROM foundations_action_completions
                    WHERE client_id=%s AND cohort_id=%s AND week_number=%s AND curriculum_id=%s
                    """,
                    (client_id, cohort_id, week_number, curriculum_id),
                )


def get_foundations_community_posts(cohort_id: int, limit: int = 50) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT p.*, c.name AS member_name
                FROM foundations_community_posts p
                JOIN clients c ON c.id = p.client_id
                WHERE p.cohort_id = %s
                ORDER BY p.created_at DESC
                LIMIT %s
                """,
                (cohort_id, limit),
            )
            return cursor.fetchall()


def add_foundations_community_post(client_id: int, cohort_id: int, week_number: int, body: str) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_community_posts (client_id, cohort_id, week_number, body)
                VALUES (%s,%s,%s,%s)
                """,
                (client_id, cohort_id, week_number, body.strip()),
            )


def get_foundations_private_messages(client_id: int, cohort_id: int) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM foundations_private_messages
                WHERE client_id=%s AND cohort_id=%s
                ORDER BY created_at ASC
                """,
                (client_id, cohort_id),
            )
            return cursor.fetchall()


def add_foundations_private_message(client_id: int, cohort_id: int, sender_type: str, body: str) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_private_messages (client_id, cohort_id, sender_type, body)
                VALUES (%s,%s,%s,%s)
                """,
                (client_id, cohort_id, sender_type, body.strip()),
            )




def get_foundations_reflections_for_week(cohort_id: int, week_number: int) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT r.*, c.name AS member_name, c.email AS member_email
                FROM foundations_reflections r
                JOIN clients c ON c.id = r.client_id
                WHERE r.cohort_id=%s AND r.week_number=%s
                ORDER BY r.updated_at DESC
                """,
                (cohort_id, week_number),
            )
            return cursor.fetchall()


def set_foundations_reflection_comment(reflection_id: int, coach_comment: str) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE foundations_reflections
                SET coach_comment=%s, updated_at=NOW()
                WHERE id=%s
                """,
                (coach_comment.strip(), reflection_id),
            )


def get_foundations_private_threads(cohort_id: int) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT client_id, MAX(created_at) AS last_message_at
                FROM foundations_private_messages
                WHERE cohort_id=%s
                GROUP BY client_id
                ORDER BY last_message_at DESC
                """,
                (cohort_id,),
            )
            return cursor.fetchall()

def get_foundations_reflection(client_id: int, cohort_id: int, week_number: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT * FROM foundations_reflections
                WHERE client_id=%s AND cohort_id=%s AND week_number=%s
                """,
                (client_id, cohort_id, week_number),
            )
            return cursor.fetchone()


def save_foundations_reflection(client_id: int, cohort_id: int, week_number: int, reflection: str) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO foundations_reflections
                    (client_id, cohort_id, week_number, reflection, submitted_at, updated_at)
                VALUES (%s,%s,%s,%s,NOW(),NOW())
                ON CONFLICT (client_id, cohort_id, week_number) DO UPDATE
                SET reflection=EXCLUDED.reflection, submitted_at=NOW(), updated_at=NOW()
                """,
                (client_id, cohort_id, week_number, reflection.strip()),
            )

def get_foundations_members_by_client_token(access_token: str) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    c.id AS client_id,
                    c.name,
                    c.email,
                    e.id AS enrollment_id,
                    e.status AS enrollment_status,
                    co.id AS cohort_id,
                    co.name AS cohort_name,
                    co.start_date AS cohort_start_date
                FROM client_portal_access p
                JOIN clients c ON c.id = p.client_id
                JOIN foundations_enrollments e ON e.client_id = c.id
                JOIN foundations_cohorts co ON co.id = e.cohort_id
                WHERE p.access_token = %s
                  AND p.enabled = TRUE
                  AND e.status = 'enrolled'
                  AND co.program = 'foundations'
                ORDER BY co.start_date, co.id, e.id
                """,
                (access_token,),
            )
            return cursor.fetchall()


def get_foundations_member_by_client_token(access_token: str, cohort_id=None) -> dict[str, Any] | None:
    memberships = get_foundations_members_by_client_token(access_token)
    if not cohort_id:
        return memberships[0] if memberships else None
    return next((m for m in memberships if str(m["cohort_id"]) == str(cohort_id)), None)


def get_foundations_cohort_members(cohort_id: int) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    e.id AS enrollment_id,
                    e.status AS enrollment_status,
                    e.enrolled_at, e.withdrawn_at, e.payment_status, e.payment_confirmed_at,
                    e.welcome_pending,
                    a.id AS application_id,
                    a.name,
                    a.email,
                    a.phone,
                    a.status AS application_status,
                    c.id AS client_id
                FROM foundations_enrollments AS e
                JOIN transformation_applications AS a
                    ON a.id = e.application_id
                LEFT JOIN clients AS c
                    ON c.id = e.client_id
                WHERE e.cohort_id = %s
                ORDER BY e.enrolled_at ASC, a.name ASC
                """,
                (cohort_id,),
            )
            return cursor.fetchall()


def _provision_foundations_client(cursor, application_id, start_date, client_id=None):
    """Create or reuse one client and ensure stable portal access in the enrolment transaction."""
    if client_id is None:
        cursor.execute(
            """SELECT name, email, phone FROM transformation_applications WHERE id=%s""",
            (application_id,),
        )
        applicant = cursor.fetchone()
        if not applicant or not (applicant["email"] or "").strip():
            raise ValueError("A valid applicant email is required for Foundations enrolment.")
        email = applicant["email"].strip().lower()
        # Serialize client creation for the same email across overlapping cohorts.
        # The transaction lock is released automatically on commit or rollback.
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (email,))
        cursor.execute(
            "SELECT id FROM clients WHERE LOWER(BTRIM(email))=%s ORDER BY id LIMIT 2",
            (email,),
        )
        profiles = cursor.fetchall()
        if len(profiles) > 1:
            raise ValueError("This email matches multiple client profiles. Resolve the duplicates before enrolment.")
        if profiles:
            client_id = profiles[0]["id"]
        else:
            cursor.execute(
                """INSERT INTO clients (name, email, phone, program, start_date)
                   VALUES (%s, %s, %s, 'Foundations', %s) RETURNING id""",
                (applicant["name"], email, applicant["phone"], start_date),
            )
            client_id = cursor.fetchone()["id"]
    # Never rotate an existing token or re-enable a disabled member portal.
    cursor.execute(
        """INSERT INTO client_portal_access (client_id, access_token)
           VALUES (%s, %s) ON CONFLICT (client_id) DO NOTHING""",
        (client_id, secrets.token_urlsafe(32)),
    )
    return client_id


def _enroll_foundations(cursor, application_id: int, cohort_name: str, payment_status: str = "") -> bool:
    # Serialize all enrolment attempts for this cohort: checking capacity
    # without locking permits concurrent coaches to oversell the last seat.
    cursor.execute(
        "SELECT id, capacity, start_date FROM foundations_cohorts WHERE name = %s AND program='foundations' FOR UPDATE",
        (cohort_name,),
    )
    cohort = cursor.fetchone()
    if not cohort:
        return False
    cursor.execute(
        """SELECT e.application_id, e.status, e.client_id
           FROM foundations_enrollments e
           JOIN transformation_applications existing ON existing.id=e.application_id
           JOIN transformation_applications incoming ON incoming.id=%s
           WHERE e.cohort_id=%s
             AND (e.application_id=%s OR LOWER(BTRIM(existing.email))=LOWER(BTRIM(incoming.email)))""",
        (application_id, cohort["id"], application_id),
    )
    matches = cursor.fetchall()
    if any(row["status"] == "enrolled" and row["application_id"] != application_id for row in matches):
        raise ValueError("This email is already enrolled in Foundations.")
    own = next((row for row in matches if row["application_id"] == application_id), None)
    if not own or own["status"] != "enrolled":
        if payment_status not in {"paid", "arranged"}:
            raise ValueError("Confirm payment received or an agreed payment arrangement before enrolment.")
        cursor.execute(
            "SELECT COUNT(*) AS count FROM foundations_enrollments WHERE cohort_id=%s AND status='enrolled'",
            (cohort["id"],),
        )
        if cohort["capacity"] is not None and cursor.fetchone()["count"] >= cohort["capacity"]:
            raise ValueError("Foundations cohort is full. No seat was allocated; keep the applicant on the waitlist or follow-up list.")
    client_id = _provision_foundations_client(
        cursor, application_id, cohort["start_date"], own.get("client_id") if own else None
    )
    cursor.execute(
        """INSERT INTO foundations_enrollments AS e
           (cohort_id, application_id, client_id, status, payment_status, payment_confirmed_at, welcome_pending)
           VALUES (%s, %s, %s, 'enrolled', %s, CASE WHEN %s IN ('paid','arranged') THEN NOW() END, TRUE)
           ON CONFLICT (cohort_id, application_id) DO UPDATE
           SET status='enrolled', client_id=EXCLUDED.client_id,
               payment_status=CASE WHEN e.status='enrolled' THEN e.payment_status ELSE EXCLUDED.payment_status END,
               payment_confirmed_at=CASE WHEN e.status='enrolled' THEN e.payment_confirmed_at ELSE EXCLUDED.payment_confirmed_at END,
               welcome_pending=CASE WHEN e.status='enrolled' THEN e.welcome_pending ELSE TRUE END,
               withdrawn_at=NULL""",
        (cohort["id"], application_id, client_id, payment_status or "unrecorded", payment_status or "unrecorded"),
    )
    return True


def enroll_foundations_application(
    application_id: int,
    cohort_name: str = 'NourisHer Foundations — January 2027',
    payment_status: str = "",
) -> bool:
    with get_connection() as connection, connection.cursor() as cursor:
        return _enroll_foundations(cursor, application_id, cohort_name, payment_status)


def update_lead_crm(
    lead_type: str,
    lead_id: int,
    status: str,
    coach_notes: str | None,
    follow_up_date: str | None,
    foundations_cohort_id: int | None = None,
    programme_today: date | None = None,
    preserve_follow_up: bool = False,
    confirm_enrolment: bool = False,
    payment_status: str = "",
) -> bool:
    allowed_statuses = {
        "new",
        "contacted",
        "clarity_call_booked",
        "foundations_accepted",
        "foundations_payment_pending",
        "joined_foundations",
        "joined_transformation",
        "follow_up_later",
        "closed",
    }

    if status not in allowed_statuses:
        raise ValueError("Invalid lead status")

    if lead_type == "assessment":
        table_name = "snapshot_submissions"
        snapshot_id = lead_id
        application_id = None

    elif lead_type == "application":
        table_name = "transformation_applications"
        snapshot_id = None
        application_id = lead_id

    else:
        raise ValueError("Invalid lead type")

    clean_note = coach_notes.strip() if coach_notes else None
    new_follow_up = follow_up_date or None

    with get_connection() as connection:
        with connection.cursor() as cursor:

            # Serialize updates for this application before checking its cohort
            # or writing a timeline event. This also makes repeated confirmation safe.
            cursor.execute(
                f"""
                SELECT
                    status,
                    coach_notes,
                    follow_up_date
                FROM {table_name}
                WHERE id = %s
                FOR NO KEY UPDATE
                """,
                (lead_id,),
            )

            existing = cursor.fetchone()

            if not existing:
                return False

            old_status = existing["status"]
            old_follow_up = existing["follow_up_date"]
            if preserve_follow_up:
                new_follow_up = old_follow_up.isoformat() if old_follow_up else None
            newly_enrolled = False
            enrolled_cohort_name = None

            # Only explicit confirmation allocates or repairs a membership.
            # Ordinary CRM edits must never replay enrolment side effects.
            if confirm_enrolment:
                if status != "joined_foundations" or application_id is None:
                    raise ValueError("A Foundations application is required before enrolment.")
                cursor.execute(
                    """
                    SELECT application_data
                    FROM transformation_applications
                    WHERE id = %s
                    """,
                    (application_id,),
                )
                application_row = cursor.fetchone()
                application_data = application_row.get("application_data") if application_row else {}
                cursor.execute(
                    """SELECT c.id,c.name,c.start_date FROM foundations_enrollments e
                    JOIN foundations_cohorts c ON c.id=e.cohort_id
                    WHERE e.application_id=%s AND e.status='enrolled' AND c.program='foundations' ORDER BY e.id LIMIT 1""",
                    (application_id,),
                )
                existing_cohort=cursor.fetchone()
                if existing_cohort:
                    if foundations_cohort_id and foundations_cohort_id != existing_cohort["id"]:
                        raise ValueError("This application is already enrolled in another cohort. Use its existing cohort.")
                    target=existing_cohort
                else:
                    if not is_foundations_application(application_data):
                        raise ValueError("Only Foundations applicants can be enrolled in this cohort.")
                    if not foundations_cohort_id:
                        raise ValueError("Choose a Foundations cohort before confirming enrolment.")
                    cursor.execute("SELECT id,name,start_date FROM foundations_cohorts WHERE id=%s AND program='foundations'", (foundations_cohort_id,))
                    target=cursor.fetchone()
                    if not target:
                        raise ValueError("Foundations cohort not found.")
                    if (programme_today or date.today()) > target["start_date"] + timedelta(days=111):
                        raise ValueError("This Foundations cohort has ended. Choose an upcoming or active cohort.")
                if not existing_cohort and payment_status not in {"paid", "arranged"}:
                    raise ValueError("Confirm payment received or an agreed payment arrangement before enrolment.")
                if not _enroll_foundations(cursor, application_id, target["name"], payment_status):
                    raise ValueError("Foundations cohort not found.")
                newly_enrolled = existing_cohort is None
                enrolled_cohort_name = target["name"]
            elif status == "joined_foundations" and old_status != "joined_foundations":
                raise ValueError("Use Confirm enrolment in the Foundations section to join a cohort.")

            # Save the latest values.
            # A blank note does not erase the previous stored note.
            cursor.execute(
                f"""
                UPDATE {table_name}
                SET
                    status = %s,
                    coach_notes = COALESCE(%s, coach_notes),
                    follow_up_date = %s
                WHERE id = %s
                """,
                (
                    status,
                    clean_note,
                    new_follow_up,
                    lead_id,
                ),
            )

            def create_event(
                *,
                event_type: str,
                title: str,
                details: str | None = None,
            ) -> None:
                cursor.execute(
                    """
                    INSERT INTO lead_events (
                        snapshot_id,
                        application_id,
                        event_type,
                        title,
                        details
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        snapshot_id,
                        application_id,
                        event_type,
                        title,
                        details,
                    ),
                )

            # Also record a repaired legacy lead that had the final stage but
            # no enrolment. Repeat confirmations do not duplicate the event.
            if status != old_status or newly_enrolled:
                status_event_types = {
                    "clarity_call_booked": "clarity_call_booked",
                    "foundations_accepted": "foundations_accepted",
                    "foundations_payment_pending": "foundations_payment_pending",
                    "joined_foundations": "joined_foundations",
                    "joined_transformation": "joined_transformation",
                    "closed": "lead_closed",
                }

                status_titles = {
                    "new": "Lead moved to New",
                    "contacted": "Lead contacted",
                    "clarity_call_booked": "Clarity Call Booked",
                    "foundations_accepted": "Foundations Accepted",
                    "foundations_payment_pending": "Foundations Payment Pending",
                    "joined_foundations": "Joined Foundations",
                    "joined_transformation": "Joined Transformation",
                    "follow_up_later": "Follow-up Later",
                    "closed": "Lead closed",
                }

                previous_status = (
                    old_status.replace("_", " ").title()
                    if old_status
                    else "Not set"
                )

                create_event(
                    event_type=status_event_types.get(
                        status,
                        "status_changed",
                    ),
                    title=status_titles.get(
                        status,
                        "Lead status changed",
                    ),
                    details=(f"Previous status: {previous_status}; Cohort: {enrolled_cohort_name}"
                             if enrolled_cohort_name else f"Previous status: {previous_status}"),
                )

            # Every new note becomes a permanent timeline entry.
            if clean_note:
                create_event(
                    event_type="coach_note",
                    title="Sushma added",
                    details=clean_note,
                )

            old_follow_up_text = (
                old_follow_up.isoformat()
                if old_follow_up
                else None
            )

            # Record only new, changed or removed follow-up dates.
            if new_follow_up != old_follow_up_text:
                if new_follow_up:
                    friendly_date = date.fromisoformat(
                        new_follow_up
                    ).strftime("%d %b %Y")

                    create_event(
                        event_type="follow_up",
                        title="Follow-up scheduled",
                        details=friendly_date,
                    )

                elif old_follow_up:
                    create_event(
                        event_type="follow_up",
                        title="Follow-up removed",
                        details=old_follow_up.strftime(
                            "%d %b %Y"
                        ),
                    )

            return True

def confirm_foundations_enrolment(application_id: int, cohort_id: int, programme_today: date,
                                  payment_status: str = "") -> bool:
    """One coach action: allocate the seat, provision portal access and update CRM atomically."""
    if cohort_id <= 0:
        raise ValueError("Choose a Foundations cohort before confirming enrolment.")
    return update_lead_crm(
        lead_type="application", lead_id=application_id, status="joined_foundations",
        coach_notes=None, follow_up_date=None, foundations_cohort_id=cohort_id,
        programme_today=programme_today, preserve_follow_up=True, confirm_enrolment=True,
        payment_status=payment_status,
    )


def add_lead_event(
    *,
    snapshot_id: int | None = None,
    application_id: int | None = None,
    event_type: str,
    title: str,
    details: str | None = None,
) -> int:
    if snapshot_id is None and application_id is None:
        raise ValueError(
            "A timeline event requires a snapshot or application ID"
        )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO lead_events (
                    snapshot_id,
                    application_id,
                    event_type,
                    title,
                    details
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    snapshot_id,
                    application_id,
                    event_type,
                    title,
                    details,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError("Timeline event could not be saved")

            return int(row["id"])

def get_lead_events(
    *,
    snapshot_id: int | None = None,
    application_id: int | None = None,
) -> list[dict[str, Any]]:
    if snapshot_id is None and application_id is None:
        return []

    conditions = []
    parameters = []

    if snapshot_id is not None:
        conditions.append("snapshot_id = %s")
        parameters.append(snapshot_id)

    if application_id is not None:
        conditions.append("application_id = %s")
        parameters.append(application_id)

    where_clause = " OR ".join(conditions)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT
                    id,
                    snapshot_id,
                    application_id,
                    event_type,
                    title,
                    details,
                    created_at
                FROM lead_events
                WHERE {where_clause}
                ORDER BY created_at DESC, id DESC
                """,
                tuple(parameters),
            )

            return cursor.fetchall()
def upsert_clarity_call_appointment(
    *,
    external_appointment_id: str,
    calendar_id: str,
    contact_id: str | None,
    name: str | None,
    email: str | None,
    phone: str | None,
    appointment_status: str | None,
    title: str | None,
    meeting_location: str | None,
    start_time: str,
    end_time: str | None,
    raw_payload: dict[str, Any],
) -> int:
    """
    Persist a Synamate appointment using the TRUE calendar identity from the
    nested webhook payload when available.

    This intentionally does not trust the legacy calendar_id argument because
    older workflow payloads supplied a workflow/trigger-level id there.
    """
    calendar_payload = (
        raw_payload.get("calendar")
        if isinstance(raw_payload, dict)
        else None
    )
    if not isinstance(calendar_payload, dict):
        calendar_payload = {}

    true_calendar_id = (
        str(calendar_payload.get("id") or "").strip()
        or calendar_id
    )
    calendar_name = (
        str(calendar_payload.get("calendarName") or "").strip()
        or None
    )
    true_title = (
        str(calendar_payload.get("title") or "").strip()
        or title
    )

    # Synamate currently sends the appointment status in the nested calendar
    # object using both correctly and incorrectly spelled keys across payloads.
    nested_status = (
        calendar_payload.get("appoinmentStatus")
        or calendar_payload.get("appointmentStatus")
        or calendar_payload.get("status")
    )
    true_status = (
        str(nested_status).strip()
        if nested_status is not None
        else appointment_status
    )

    nested_location = calendar_payload.get("address")
    true_meeting_location = (
        str(nested_location).strip()
        if nested_location
        else meeting_location
    )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO clarity_call_appointments (
                    external_appointment_id,
                    calendar_id,
                    calendar_name,
                    contact_id,
                    name,
                    email,
                    phone,
                    appointment_status,
                    title,
                    meeting_location,
                    start_time,
                    end_time,
                    raw_payload
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (external_appointment_id)
                DO UPDATE SET
                    calendar_id = EXCLUDED.calendar_id,
                    calendar_name = EXCLUDED.calendar_name,
                    contact_id = EXCLUDED.contact_id,
                    name = EXCLUDED.name,
                    email = EXCLUDED.email,
                    phone = EXCLUDED.phone,
                    appointment_status = EXCLUDED.appointment_status,
                    title = EXCLUDED.title,
                    meeting_location = EXCLUDED.meeting_location,
                    start_time = EXCLUDED.start_time,
                    end_time = EXCLUDED.end_time,
                    raw_payload = EXCLUDED.raw_payload,
                    updated_at = NOW()
                RETURNING id
                """,
                (
                    external_appointment_id,
                    true_calendar_id,
                    calendar_name,
                    contact_id,
                    name,
                    email,
                    phone,
                    true_status,
                    true_title,
                    true_meeting_location,
                    start_time,
                    end_time,
                    json.dumps(raw_payload),
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Synamate appointment could not be saved"
                )

            return int(row["id"])



def get_clarity_calls_for_day(
    *,
    start_time: str,
    end_time: str,
) -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    external_appointment_id,
                    calendar_id,
                    contact_id,
                    name,
                    email,
                    phone,
                    appointment_status,
                    title,
                    meeting_location,
                    start_time,
                    end_time
                FROM clarity_call_appointments
                WHERE
                    start_time >= %s
                    AND start_time < %s
                    AND COALESCE(appointment_status, '') NOT IN (
                        'cancelled',
                        'canceled'
                    )
                ORDER BY start_time ASC
                """,
                (
                    start_time,
                    end_time,
                ),
            )

            return cursor.fetchall()
def create_client(
    name,
    email=None,
    phone=None,
    program="Transformation",
):
    conn = get_connection()

    with conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO clients
                (
                    name,
                    email,
                    phone,
                    program
                )
                VALUES
                (%s, %s, %s, %s)
                RETURNING id
                """,
                (
                    name,
                    email,
                    phone,
                    program,
                ),
            )
            
            row = cursor.fetchone()
            
            if not row:
                raise RuntimeError(
                    "Client could not be created"
                )
            
            return int(row["id"])
def get_clients():
    conn = get_connection()

    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM clients
            ORDER BY name
            """
        )

        return cursor.fetchall()

def get_client(client_id):
    conn = get_connection()

    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT *
            FROM clients
            WHERE id=%s
            """,
            (client_id,),
        )

        return cursor.fetchone()
        
def update_client_status(client_id: int, status: str) -> bool:
    """Update a client's dashboard status."""
    allowed_statuses = {"active", "inactive"}
    if status not in allowed_statuses:
        raise ValueError(f"Invalid client status: {status}")

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE clients
                SET status = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (status, client_id),
            )
            return cursor.rowcount > 0


def update_client_start_date(client_id: int, start_date) -> bool:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE clients
                SET start_date = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (start_date, client_id),
            )
            return cursor.rowcount > 0


def update_client_phone(client_id: int, phone: str | None) -> bool:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE clients
                SET phone = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (phone, client_id),
            )
            return cursor.rowcount > 0


def create_weekly_checkin(
    client_id: int,
    call_date,
    weight_kg=None,
    next_call_date=None,
    next_call_time=None,
    wins=None,
    struggles=None,
    improvements_needed=None,
    coach_support=None,
    client_feedback=None,
    private_coach_note=None,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO client_weekly_checkins (
                    client_id,
                    call_date,
                    weight_kg,
                    next_call_date,
                    next_call_time,
                    wins,
                    struggles,
                    improvements_needed,
                    coach_support,
                    client_feedback,
                    private_coach_note
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                RETURNING id
                """,
                (
                    client_id,
                    call_date,
                    weight_kg,
                    next_call_date,
                    next_call_time,
                    wins,
                    struggles,
                    improvements_needed,
                    coach_support,
                    client_feedback,
                    private_coach_note,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Weekly check-in could not be created"
                )

            return int(row["id"])


def update_weekly_checkin(
    checkin_id: int,
    client_id: int,
    call_date,
    weight_kg=None,
    next_call_date=None,
    next_call_time=None,
    wins=None,
    struggles=None,
    improvements_needed=None,
    coach_support=None,
    client_feedback=None,
    private_coach_note=None,
):
    """Update one existing coaching check-in owned by this client."""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE client_weekly_checkins
                SET
                    call_date = %s,
                    weight_kg = COALESCE(%s, weight_kg),
                    next_call_date = %s,
                    next_call_time = %s,
                    wins = %s,
                    struggles = %s,
                    improvements_needed = %s,
                    coach_support = %s,
                    client_feedback = %s,
                    private_coach_note = %s,
                    updated_at = NOW()
                WHERE id = %s
                  AND client_id = %s
                RETURNING id
                """,
                (
                    call_date,
                    weight_kg,
                    next_call_date,
                    next_call_time,
                    wins,
                    struggles,
                    improvements_needed,
                    coach_support,
                    client_feedback,
                    private_coach_note,
                    checkin_id,
                    client_id,
                ),
            )
            row = cursor.fetchone()
            if not row:
                raise RuntimeError("Weekly check-in could not be updated")
            return int(row["id"])

def get_client_checkins(client_id: int):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM client_weekly_checkins
                WHERE client_id = %s
                ORDER BY call_date DESC, id DESC
                """,
                (client_id,),
            )

            return cursor.fetchall()


def get_calls_today():
    today = date.today()

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    c.id AS client_id,
                    c.name,
                    c.program,
                    w.next_call_date,
                    w.next_call_time
                FROM client_weekly_checkins w
                JOIN clients c
                    ON c.id = w.client_id
                WHERE
                    w.next_call_date = %s
                    AND c.status = 'active'
                ORDER BY
                    w.next_call_time NULLS LAST,
                    c.name
                """,
                (today,),
            )

            return cursor.fetchall()


def get_calls_this_week():
    today = date.today()
    end_of_week = today + timedelta(
        days=6 - today.weekday()
    )

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    c.id AS client_id,
                    c.name,
                    c.program,
                    w.next_call_date,
                    w.next_call_time
                FROM client_weekly_checkins w
                JOIN clients c
                    ON c.id = w.client_id
                WHERE
                    w.next_call_date BETWEEN %s AND %s
                    AND c.status = 'active'
                ORDER BY
                    w.next_call_date,
                    w.next_call_time NULLS LAST,
                    c.name
                """,
                (
                    today,
                    end_of_week,
                ),
            )

            return cursor.fetchall()
            
def get_client_summaries():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    c.id,
                    c.name,
                    c.email,
                    c.phone,
                    c.program,
                    c.status,
                    c.start_date,

                    latest.weight_kg
                        AS current_weight_kg,

                    latest.next_call_date,
                    latest.next_call_time

                FROM clients c

                LEFT JOIN LATERAL (
                    SELECT
                        w.weight_kg,
                        w.next_call_date,
                        w.next_call_time
                    FROM client_weekly_checkins w
                    WHERE w.client_id = c.id
                    ORDER BY
                        w.call_date DESC,
                        w.id DESC
                    LIMIT 1
                ) latest ON TRUE

                ORDER BY
                    CASE
                        WHEN c.status = 'active'
                        THEN 0
                        ELSE 1
                    END,
                    c.name
                """
            )

            return cursor.fetchall()
            
def create_client_action(
    client_id: int,
    action_name: str,
    target_count: int | None,
    target_unit: str | None,
    start_date,
    end_date=None,
    checkin_id=None,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO client_action_plans (
                    client_id,
                    checkin_id,
                    action_name,
                    target_count,
                    target_unit,
                    start_date,
                    end_date
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING id
                """,
                (
                    client_id,
                    checkin_id,
                    action_name,
                    target_count,
                    target_unit,
                    start_date,
                    end_date,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Client action could not be created"
                )

            return int(row["id"])


def get_client_actions(
    client_id: int,
    status: str | None = None,
    start_date=None,
    end_date=None,
):
    """
    Fetch client action-plan rows.

    With a date period: return plans overlapping that period.
    Without a period: status='active' means active today.
    """
    conditions = ["client_id = %s"]
    params = [client_id]

    if status:
        conditions.append("status = %s")
        params.append(status)

    if start_date is not None and end_date is not None:
        conditions.append("start_date <= %s")
        conditions.append("(end_date IS NULL OR end_date >= %s)")
        params.extend([end_date, start_date])
    elif status == "active":
        conditions.append("start_date <= CURRENT_DATE")
        conditions.append("(end_date IS NULL OR end_date >= CURRENT_DATE)")

    where_clause = " AND ".join(conditions)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT *
                FROM client_action_plans
                WHERE {where_clause}
                ORDER BY start_date DESC, id DESC
                """,
                tuple(params),
            )
            return cursor.fetchall()



def complete_client_action(
    action_id: int,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE client_action_plans
                SET status = 'completed'
                WHERE id = %s
                """,
                (action_id,),
            )

def save_daily_tracking(
    client_id: int,
    tracked_on,
    protein: bool | None = None,
    water: bool | None = None,
    steps: int | None = None,
    strength_training: bool | None = None,
    stress_score: int | None = None,
    mood_score: int | None = None,
    weight_kg: float | None = None,
    note: str | None = None,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO client_daily_tracking (
                    client_id,
                    tracked_on,
                    protein,
                    water,
                    steps,
                    strength_training,
                    stress_score,
                    mood_score,
                    weight_kg,
                    note
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                ON CONFLICT (
                    client_id,
                    tracked_on
                )
                DO UPDATE SET
                    protein = EXCLUDED.protein,
                    water = EXCLUDED.water,

                    steps = COALESCE(
                        EXCLUDED.steps,
                        client_daily_tracking.steps
                    ),

                    strength_training =
                        EXCLUDED.strength_training,

                    stress_score = COALESCE(
                        EXCLUDED.stress_score,
                        client_daily_tracking.stress_score
                    ),

                    mood_score = COALESCE(
                        EXCLUDED.mood_score,
                        client_daily_tracking.mood_score
                    ),

                    weight_kg = COALESCE(
                        EXCLUDED.weight_kg,
                        client_daily_tracking.weight_kg
                    ),

                    note = COALESCE(
                        EXCLUDED.note,
                        client_daily_tracking.note
                    ),

                    updated_at = NOW()

                RETURNING id
                """,
                (
                    client_id,
                    tracked_on,
                    protein,
                    water,
                    steps,
                    strength_training,
                    stress_score,
                    mood_score,
                    weight_kg,
                    note,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Daily tracking could not be saved"
                )

            return int(row["id"])
            

def get_client_tracking(
    client_id: int,
    start_date=None,
    end_date=None,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:

            if start_date and end_date:
                cursor.execute(
                    """
                    SELECT *
                    FROM client_daily_tracking
                    WHERE client_id = %s
                      AND tracked_on
                          BETWEEN %s AND %s
                    ORDER BY tracked_on
                    """,
                    (
                        client_id,
                        start_date,
                        end_date,
                    ),
                )
            else:
                cursor.execute(
                    """
                    SELECT *
                    FROM client_daily_tracking
                    WHERE client_id = %s
                    ORDER BY tracked_on DESC
                    """,
                    (client_id,),
                )

            return cursor.fetchall()          

def save_client_intake(
    client_id: int,
    intake_date,
    current_situation=None,
    primary_goal=None,
    secondary_goals=None,
    goal_weight_kg=None,
    coach_focus=None,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO client_intakes (
                    client_id,
                    intake_date,
                    current_situation,
                    primary_goal,
                    secondary_goals,
                    goal_weight_kg,
                    coach_focus
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (client_id)
                DO UPDATE SET
                    intake_date = EXCLUDED.intake_date,
                    current_situation =
                        EXCLUDED.current_situation,
                    primary_goal =
                        EXCLUDED.primary_goal,
                    secondary_goals =
                        EXCLUDED.secondary_goals,
                    goal_weight_kg =
                        EXCLUDED.goal_weight_kg,
                    coach_focus =
                        EXCLUDED.coach_focus,
                    updated_at = NOW()
                RETURNING id
                """,
                (
                    client_id,
                    intake_date,
                    current_situation,
                    primary_goal,
                    secondary_goals,
                    goal_weight_kg,
                    coach_focus,
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Client intake could not be saved"
                )

            return int(row["id"])


def get_client_intake(
    client_id: int,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM client_intakes
                WHERE client_id = %s
                """,
                (client_id,),
            )

            return cursor.fetchone()

def save_client_measurement(
    client_id: int,
    measured_on,
    weight_kg=None,
    upper_arm=None,
    chest=None,
    waist=None,
    lower_abdomen=None,
    hip=None,
    thigh=None,
    measurement_unit="cm",
    checkin_id=None,
):
    # Store all body measurements in centimetres.
    def to_cm(value):
        if value is None:
            return None

        value = float(value)

        if measurement_unit == "inches":
            return round(value * 2.54, 2)

        return value

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO client_measurements (
                    client_id,
                    checkin_id,
                    measured_on,
                    weight_kg,
                    upper_arm_cm,
                    chest_cm,
                    waist_cm,
                    lower_abdomen_cm,
                    hip_cm,
                    thigh_cm
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                RETURNING id
                """,
                (
                    client_id,
                    checkin_id,
                    measured_on,
                    weight_kg,
                    to_cm(upper_arm),
                    to_cm(chest),
                    to_cm(waist),
                    to_cm(lower_abdomen),
                    to_cm(hip),
                    to_cm(thigh),
                ),
            )

            row = cursor.fetchone()

            if not row:
                raise RuntimeError(
                    "Client measurement could not be saved"
                )

            return int(row["id"])

def get_client_measurements(
    client_id: int,
):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM client_measurements
                WHERE client_id = %s
                ORDER BY measured_on DESC, id DESC
                """,
                (client_id,),
            )

            return cursor.fetchall()
            
if __name__ == "__main__":
    create_database()
    print("Database updated successfully.")



def _normalise_phone_digits(value: str | None) -> str:
    if not value:
        return ""
    return "".join(character for character in value if character.isdigit())


def get_synamate_appointments_between(
    start_time,
    end_time,
    calendar_id: str | None = None,
):
    conditions = [
        "start_time >= %s",
        "start_time < %s",
        "COALESCE(LOWER(appointment_status), '') NOT IN ('cancelled', 'canceled')",
    ]
    params = [start_time, end_time]

    if calendar_id:
        conditions.append("calendar_id = %s")
        params.append(calendar_id)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT *
                FROM clarity_call_appointments
                WHERE {' AND '.join(conditions)}
                ORDER BY start_time ASC
                ''',
                tuple(params),
            )
            return cursor.fetchall()


def get_next_synamate_appointment_for_person(
    *,
    email: str | None = None,
    phone: str | None = None,
    after_time=None,
    calendar_id: str | None = None,
):
    if not email and not phone:
        return None

    phone_digits = _normalise_phone_digits(phone)
    person_conditions = []
    params = []

    if email:
        person_conditions.append("LOWER(COALESCE(email, '')) = LOWER(%s)")
        params.append(email.strip())

    if phone_digits:
        person_conditions.append(
            "regexp_replace(COALESCE(phone, ''), '[^0-9]', '', 'g') = %s"
        )
        params.append(phone_digits)

    if not person_conditions:
        return None

    where_person = " OR ".join(person_conditions)
    calendar_clause = ""

    if calendar_id:
        calendar_clause = "AND calendar_id = %s"
        params.append(calendar_id)

    params.append(after_time)

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f'''
                SELECT *
                FROM clarity_call_appointments
                WHERE ({where_person})
                  {calendar_clause}
                  AND start_time >= COALESCE(%s, NOW())
                  AND COALESCE(LOWER(appointment_status), '') NOT IN (
                      'cancelled', 'canceled'
                  )
                ORDER BY start_time ASC
                LIMIT 1
                ''',
                tuple(params),
            )
            return cursor.fetchone()



def _normalise_calendar_name(value: str | None) -> str:
    return " ".join(
        (value or "")
        .strip()
        .lower()
        .replace("-", " ")
        .replace("_", " ")
        .split()
    )


def _calendar_name_candidates(row: dict) -> list[str]:
    """
    Extract possible human calendar names from fields already captured by the
    Synamate webhook. This intentionally avoids depending on an undocumented
    external calendar-list API.
    """
    candidates = []

    title = row.get("title")
    if title:
        candidates.append(str(title))

    payload = row.get("raw_payload") or {}

    def walk(value, key_hint=""):
        if isinstance(value, dict):
            for key, child in value.items():
                key_lower = str(key).lower()
                if (
                    isinstance(child, (str, int, float))
                    and (
                        "calendar" in key_lower
                        or key_lower in {"title", "name"}
                    )
                ):
                    candidates.append(str(child))
                walk(child, key_lower)
        elif isinstance(value, list):
            for child in value:
                walk(child, key_hint)

    walk(payload)

    # Keep order but remove duplicates/empty strings.
    seen = set()
    result = []
    for candidate in candidates:
        candidate = str(candidate).strip()
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        result.append(candidate)

    return result


def resolve_synamate_calendar_id(
    *,
    role: str,
    expected_name: str,
    explicit_calendar_id: str | None = None,
):
    """
    Resolve the real Synamate calendar ID from calendar_name captured from
    raw_payload["calendar"]["calendarName"].

    Explicit IDs remain supported only as emergency overrides.
    """
    if explicit_calendar_id:
        return explicit_calendar_id.strip() or None

    target = _normalise_calendar_name(expected_name)
    if not target:
        return None

    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT calendar_id, calendar_name
                FROM clarity_call_appointments
                WHERE calendar_id IS NOT NULL
                  AND calendar_name IS NOT NULL
                ORDER BY start_time DESC
                """
            )
            rows = cursor.fetchall()

    # Prefer exact normalized name match.
    for row in rows:
        if _normalise_calendar_name(row.get("calendar_name")) == target:
            return row.get("calendar_id")

    # Safe fallback for minor wording differences.
    for row in rows:
        normalized = _normalise_calendar_name(row.get("calendar_name"))
        if normalized and (target in normalized or normalized in target):
            return row.get("calendar_id")

    return None



def get_synamate_calendar_resolution():
    """
    Diagnostic view showing how NourisHer currently maps the two known calendar
    roles from webhook history.
    """
    import os

    clarity_name = os.getenv(
        "SYNAMATE_CLARITY_CALENDAR_NAME",
        "Clarity Call with Sushma",
    ).strip()

    coaching_name = os.getenv(
        "SYNAMATE_COACHING_CALENDAR_NAME",
        "Coaching Call with Sushma",
    ).strip()

    clarity_id = resolve_synamate_calendar_id(
        role="clarity",
        expected_name=clarity_name,
        explicit_calendar_id=os.getenv(
            "SYNAMATE_CLARITY_CALENDAR_ID",
            "",
        ).strip(),
    )

    coaching_id = resolve_synamate_calendar_id(
        role="coaching",
        expected_name=coaching_name,
        explicit_calendar_id=os.getenv(
            "SYNAMATE_COACHING_CALENDAR_ID",
            "",
        ).strip(),
    )

    return {
        "clarity": {
            "name": clarity_name,
            "calendar_id": clarity_id,
        },
        "coaching": {
            "name": coaching_name,
            "calendar_id": coaching_id,
        },
    }


def get_synamate_calendar_summary():
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    calendar_id,
                    calendar_name,
                    MAX(title) AS example_title,
                    COUNT(*) AS appointment_count,
                    MAX(start_time) AS latest_start_time
                FROM clarity_call_appointments
                GROUP BY calendar_id, calendar_name
                ORDER BY latest_start_time DESC NULLS LAST
                """
            )
            return cursor.fetchall()



def get_previous_measurement_before(client_id: int, before_date):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT *
                FROM client_measurements
                WHERE client_id = %s
                  AND measured_on < %s
                ORDER BY measured_on DESC, id DESC
                LIMIT 1
                """,
                (client_id, before_date),
            )
            return cursor.fetchone()

def get_transformation_interests() -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    i.id,
                    i.snapshot_id,
                    i.name,
                    i.email,
                    i.phone,
                    i.age_range,
                    i.occupation,
                    i.goals,
                    i.frustration,
                    i.readiness,
                    i.timeline,
                    i.why_now,
                    i.source,
                    i.status,
                    i.coach_notes,
                    i.submitted_at,
                    i.updated_at,

                    a.id AS application_id,
                    a.name AS application_name,
                    a.phone AS application_phone,
                    a.email AS application_email,
                    a.status AS application_status,
                    a.submitted_at AS application_submitted_at

                FROM transformation_interest_leads AS i

                LEFT JOIN LATERAL (
                    SELECT *
                    FROM transformation_applications
                    WHERE interest_id = i.id
                      AND COALESCE(
                          application_data->>'form_type',
                          ''
                      ) <> 'event_lead'
                    ORDER BY submitted_at DESC
                    LIMIT 1
                ) AS a ON TRUE

                WHERE i.status <> 'pending'
                ORDER BY i.submitted_at DESC
                """
            )
            return cursor.fetchall()


def get_pending_paid_transformation_interests() -> list[dict[str, Any]]:
    """Return paid Transformation interests still waiting for booking recovery."""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    i.id,
                    i.name,
                    i.phone,
                    i.status,
                    i.source,
                    i.submitted_at,
                    p.payment_id,
                    p.amount,
                    p.paid_at
                FROM transformation_interest_leads AS i
                INNER JOIN transformation_interest_payments AS p
                    ON p.interest_id = i.id
                WHERE i.status = 'pending'
                  AND p.status = 'paid'
                ORDER BY COALESCE(p.paid_at, i.submitted_at) DESC
                """
            )
            return cursor.fetchall()


def get_transformation_interest_by_id(
    interest_id: int,
) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    id,
                    snapshot_id,
                    name,
                    email,
                    phone,
                    age_range,
                    occupation,
                    goals,
                    frustration,
                    readiness,
                    timeline,
                    why_now,
                    source,
                    status,
                    coach_notes,
                    submitted_at,
                    updated_at
                FROM transformation_interest_leads
                WHERE id = %s
                """,
                (interest_id,),
            )
            return cursor.fetchone()


def create_transformation_interest_payment_record(*, interest_id: int, razorpay_payment_link_id: str, payment_url: str, reference_id: str) -> None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO transformation_interest_payments
                    (interest_id, razorpay_payment_link_id, payment_url, reference_id, status)
                VALUES (%s, %s, %s, %s, 'created')
                ON CONFLICT (interest_id) DO UPDATE SET
                    razorpay_payment_link_id = EXCLUDED.razorpay_payment_link_id,
                    payment_url = EXCLUDED.payment_url,
                    reference_id = EXCLUDED.reference_id,
                    status = 'created',
                    updated_at = NOW()
                """,
                (interest_id, razorpay_payment_link_id, payment_url, reference_id),
            )
        connection.commit()

def get_transformation_interest_payment(interest_id: int) -> dict[str, Any] | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT * FROM transformation_interest_payments WHERE interest_id = %s",
                (interest_id,),
            )
            return cursor.fetchone()

def mark_transformation_interest_paid(*, payment_link_id: str | None, reference_id: str | None, payment_id: str | None, amount: int | None = None) -> int | None:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE transformation_interest_payments
                SET status = 'paid', payment_id = COALESCE(%s, payment_id),
                    amount = COALESCE(%s, amount), paid_at = COALESCE(paid_at, NOW()),
                    updated_at = NOW()
                WHERE razorpay_payment_link_id = %s
                   OR reference_id = %s
                RETURNING interest_id
                """,
                (payment_id, amount, payment_link_id, reference_id),
            )
            row = cursor.fetchone()
        connection.commit()
    return int(row["interest_id"]) if row else None


def promote_transformation_interest_if_qualified(
    *,
    interest_id: int | None,
    phone: str | None,
    clarity_calendar_id: str,
) -> list[dict[str, Any]]:
    """Promote a transformation enquiry only after its required qualification.

    India:
        payment marked paid + Clarity Call booked

    International:
        Clarity Call booked

    The appointment is matched against the enquiry's stored phone number.
    """
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE transformation_interest_leads AS i
                SET status = 'new',
                    updated_at = NOW()
                WHERE i.status = 'pending'
                  AND (
                      (%s::bigint IS NOT NULL AND i.id = %s::bigint)
                      OR (%s::bigint IS NULL AND %s::text <> ''
                          AND regexp_replace(COALESCE(i.phone,''),'[^0-9]','','g') = %s::text)
                  )
                  AND (
                      i.source LIKE 'international:%%'
                      OR i.source LIKE 'international-v2:%%'
                      OR EXISTS (
                          SELECT 1
                          FROM transformation_interest_payments AS p
                          WHERE p.interest_id = i.id
                            AND p.status = 'paid'
                      )
                  )
                  AND EXISTS (
                      SELECT 1
                      FROM clarity_call_appointments AS c
                      WHERE c.calendar_id = %s::text
                        AND c.created_at >= i.submitted_at
                        AND lower(COALESCE(c.appointment_status, ''))
                            NOT IN ('cancelled', 'canceled', 'invalid')
                        AND (
                            regexp_replace(COALESCE(c.phone, ''), '[^0-9]', '', 'g')
                            =
                            regexp_replace(COALESCE(i.phone, ''), '[^0-9]', '', 'g')
                            OR (
                                length(regexp_replace(COALESCE(c.phone, ''), '[^0-9]', '', 'g')) >= 10
                                AND length(regexp_replace(COALESCE(i.phone, ''), '[^0-9]', '', 'g')) >= 10
                                AND right(
                                    regexp_replace(COALESCE(c.phone, ''), '[^0-9]', '', 'g'),
                                    10
                                )
                                =
                                right(
                                    regexp_replace(COALESCE(i.phone, ''), '[^0-9]', '', 'g'),
                                    10
                                )
                            )
                        )
                  )
                RETURNING
                    i.id,
                    i.name,
                    i.phone,
                    i.occupation,
                    i.goals,
                    i.frustration,
                    i.readiness,
                    i.timeline,
                    i.why_now,
                    i.source
                """,
                (interest_id, interest_id, interest_id, ''.join(ch for ch in (phone or '') if ch.isdigit()), ''.join(ch for ch in (phone or '') if ch.isdigit()), clarity_calendar_id),
            )
            rows = cursor.fetchall()

        connection.commit()

    return rows

def get_pending_international_interests() -> list[dict[str, Any]]:
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT id,name,email,phone,source,status,submitted_at
                FROM transformation_interest_leads
                WHERE status='pending'
                AND (source LIKE 'international:%%' OR source LIKE 'international-v2:%%')
                ORDER BY submitted_at DESC
            """)
            return cursor.fetchall()

def get_clarity_appointment_for_interest(interest_id: int, calendar_id: str):
    """Use the enquiry's contact and booking window; prefer the next real call."""
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.*
                FROM clarity_call_appointments c
                JOIN transformation_interest_leads i ON i.id = %s
                WHERE c.calendar_id = %s
                  AND c.created_at >= i.submitted_at
                  AND COALESCE(LOWER(c.appointment_status),'') NOT IN ('cancelled','canceled','invalid')
                  AND (
                    (NULLIF(TRIM(i.email),'') IS NOT NULL AND LOWER(TRIM(c.email)) = LOWER(TRIM(i.email)))
                    OR (
                        NULLIF(regexp_replace(COALESCE(i.phone,''),'[^0-9]','','g'),'') IS NOT NULL
                        AND (
                            regexp_replace(COALESCE(c.phone,''),'[^0-9]','','g') = regexp_replace(COALESCE(i.phone,''),'[^0-9]','','g')
                            OR (length(regexp_replace(COALESCE(c.phone,''),'[^0-9]','','g')) >= 10
                                AND length(regexp_replace(COALESCE(i.phone,''),'[^0-9]','','g')) >= 10
                                AND right(regexp_replace(COALESCE(c.phone,''),'[^0-9]','','g'),10)
                                    = right(regexp_replace(COALESCE(i.phone,''),'[^0-9]','','g'),10))
                        )
                    )
                  )
                ORDER BY
                    CASE WHEN c.external_appointment_id LIKE 'manual-recovery:%%' THEN 1 ELSE 0 END,
                    CASE WHEN c.start_time >= NOW() THEN 0 ELSE 1 END,
                    CASE WHEN c.start_time >= NOW() THEN c.start_time END ASC,
                    c.start_time DESC
                LIMIT 1
            """, (interest_id, calendar_id))
            return cursor.fetchone()
