import psycopg2
from psycopg2.extras import RealDictCursor, register_default_jsonb
from psycopg2.pool import ThreadedConnectionPool
import json
import logging
import os
import threading
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Register JSONB adapter globally
register_default_jsonb()

# Define BASE_DIR at the very top for cross-platform absolute path resolution
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Load environment variables from absolute path
load_dotenv(os.path.join(BASE_DIR, ".env"))

DATA_DIR = os.path.join(BASE_DIR, 'data') # Still used for static files/uploads
main_loop = None

# Database configuration from .env
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "hrms_db")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")

DB_MAX_CONNECTIONS = int(os.getenv("DB_MAX_CONNECTIONS", "12"))
DB_MIN_CONNECTIONS = int(os.getenv("DB_MIN_CONNECTIONS", "1"))

_pool = None
_pool_lock = threading.Lock()
DB_POOL_WAIT_SECONDS = float(os.getenv("DB_POOL_WAIT_SECONDS", "2"))
_pool_slots = threading.BoundedSemaphore(DB_MAX_CONNECTIONS)

class DatabaseBusyError(RuntimeError):
    """Database pool capacity exhausted; callers may retry later."""

def get_db_pool():
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadedConnectionPool(
                minconn=DB_MIN_CONNECTIONS, maxconn=DB_MAX_CONNECTIONS,
                host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER,
                password=DB_PASSWORD, connect_timeout=5,
                application_name="phygitron360"
            )
    return _pool

class PooledConnectionWrapper:
    """Wraps a psycopg2 connection to override close() so it returns to the pool."""
    def __init__(self, conn, pool):
        self._conn = conn
        self._pool = pool
        self._closed = False
        
    def __getattr__(self, name):
        return getattr(self._conn, name)
        
    def close(self):
        if self._closed:
            return
        self._closed = True
        dead = bool(self._conn.closed)
        try:
            if not dead:
                # Clear committed session settings (including tenant search_path).
                self._conn.reset()
        except Exception:
            dead = True
        try:
            self._pool.putconn(self._conn, close=dead)
        finally:
            _pool_slots.release()

    def __enter__(self):
        self._conn.__enter__()
        return self
        
    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            self._conn.__exit__(exc_type, exc_val, exc_tb)
        finally:
            self.close()

import time
from psycopg2.pool import PoolError

def get_db_connection():
    """Bound waiting and return each connection exactly once."""
    if not _pool_slots.acquire(timeout=DB_POOL_WAIT_SECONDS):
        raise DatabaseBusyError("Database is busy; retry shortly")
    try:
        pool = get_db_pool()
        conn = pool.getconn()
        if conn.closed:
            pool.putconn(conn, close=True)
            conn = pool.getconn()
        return PooledConnectionWrapper(conn, pool)
    except BaseException:
        _pool_slots.release()
        raise

def create_tables(schema_name='public'):
    """Initializes the database schema for PostgreSQL."""
    conn = get_db_connection()
    try:
        cur = conn.cursor()

        # Set lock timeout so schema migrations never block indefinitely on active tables
        cur.execute("SET lock_timeout = '10s'")

        # Set Search Path for Isolation
        cur.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema_name}"')
        cur.execute(f'SET search_path TO "{schema_name}", public')

        # --- Master Registry (Only in Public) ---
        if schema_name == 'public':
            try:
                cur.execute("SAVEPOINT sp_pgvector_ext;")
                cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
                cur.execute("RELEASE SAVEPOINT sp_pgvector_ext;")
            except Exception as e:
                cur.execute("ROLLBACK TO SAVEPOINT sp_pgvector_ext;")
                logger.warning(f"pgvector extension creation notice: {e}")
            cur.execute('''
                CREATE TABLE IF NOT EXISTS tenants (
                    id TEXT PRIMARY KEY, -- tenant_acme_corp
                    company_name TEXT NOT NULL,
                    admin_email TEXT NOT NULL,
                    subdomain TEXT UNIQUE, -- acmecorp
                    plan TEXT DEFAULT 'starter',
                    modules_enabled TEXT[] DEFAULT ARRAY['source','forge','verify','deploy','lexai'],
                    subscription_status TEXT DEFAULT 'trial',
                    timezone TEXT DEFAULT 'Asia/Kolkata',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    is_active BOOLEAN DEFAULT TRUE
                )
            ''')
            
            cur.execute("""CREATE TABLE IF NOT EXISTS public.ai_usage_events (
                id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, provider TEXT NOT NULL,
                model TEXT NOT NULL, status TEXT NOT NULL, input_tokens BIGINT,
                output_tokens BIGINT, estimated_usd NUMERIC(18,8), latency_ms INTEGER,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
            cur.execute("CREATE INDEX IF NOT EXISTS ai_usage_tenant_date ON public.ai_usage_events(tenant_id,created_at)")
            cur.execute("CREATE INDEX IF NOT EXISTS ai_usage_provider_date ON public.ai_usage_events(provider,created_at)")
            cur.execute("""CREATE TABLE IF NOT EXISTS public.ai_usage_limits (
                tenant_id TEXT PRIMARY KEY, monthly_requests INTEGER NOT NULL CHECK(monthly_requests>=0))""")

            cur.execute("ALTER TABLE tenants ADD COLUMN IF NOT EXISTS timezone TEXT DEFAULT 'Asia/Kolkata'")
            cur.execute("ALTER TABLE tenants ADD COLUMN IF NOT EXISTS settings JSONB DEFAULT '{}'::jsonb")
            
            cur.execute('''
                CREATE TABLE IF NOT EXISTS sessions (
                    session_token TEXT PRIMARY KEY,
                    user_id INTEGER,
                    tenant_id TEXT, -- The schema this session belongs to
                    expires_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cur.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(session_token)")

            # --- Lead Generation / Demo Requests ---
            cur.execute('''
                CREATE TABLE IF NOT EXISTS demo_requests (
                    id SERIAL PRIMARY KEY,
                    company_name TEXT NOT NULL,
                    contact_name TEXT NOT NULL,
                    work_email TEXT NOT NULL UNIQUE,
                    job_title TEXT,
                    company_size TEXT,
                    modules_requested TEXT[],
                    current_tools TEXT,
                    discovery_source TEXT,
                    message TEXT,
                    status TEXT DEFAULT 'New', -- New, Contacted, Qualified, Demo Scheduled, Provisioned
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # --- Global Skills Market Intelligence (Shared across tenants) ---
            cur.execute('''
                CREATE TABLE IF NOT EXISTS global_skill_taxonomy (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    normalized_name TEXT UNIQUE NOT NULL,
                    category TEXT NOT NULL,
                    domain TEXT DEFAULT 'General',
                    aliases JSONB DEFAULT '[]'::jsonb,
                    lifecycle_stage TEXT DEFAULT 'stable',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cur.execute("CREATE INDEX IF NOT EXISTS idx_global_skill_norm ON global_skill_taxonomy(normalized_name)")

            cur.execute('''
                CREATE TABLE IF NOT EXISTS market_skill_baselines (
                    id SERIAL PRIMARY KEY,
                    skill_normalized TEXT NOT NULL,
                    skill_display TEXT NOT NULL,
                    category TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    demand_index DECIMAL(6, 2) DEFAULT 50.0,
                    velocity_3m DECIMAL(6, 2) DEFAULT 0.0,
                    velocity_6m DECIMAL(6, 2) DEFAULT 0.0,
                    acceleration DECIMAL(6, 2) DEFAULT 0.0,
                    trend_status TEXT DEFAULT 'stable',
                    emerging_score DECIMAL(5, 2) DEFAULT 0.0,
                    monthly_series JSONB DEFAULT '[]'::jsonb,
                    evolving_from JSONB DEFAULT '[]'::jsonb,
                    evolving_to JSONB DEFAULT '[]'::jsonb,
                    adjacent_skills JSONB DEFAULT '[]'::jsonb,
                    rationale TEXT,
                    source TEXT DEFAULT 'esco_onet_market_baseline',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(skill_normalized)
                )
            ''')
            cur.execute("CREATE INDEX IF NOT EXISTS idx_market_skill_domain ON market_skill_baselines(domain)")

            cur.execute('''
                CREATE TABLE IF NOT EXISTS market_pulse_runs (
                    id SERIAL PRIMARY KEY,
                    trigger_type TEXT DEFAULT 'manual',
                    sources_attempted JSONB DEFAULT '[]'::jsonb,
                    sources_succeeded JSONB DEFAULT '[]'::jsonb,
                    source_details JSONB DEFAULT '{}'::jsonb,
                    skills_updated INTEGER DEFAULT 0,
                    new_emerging_discovered INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'running',
                    error_summary TEXT,
                    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    completed_at TIMESTAMP
                )
            ''')

            cur.execute('''
                CREATE TABLE IF NOT EXISTS market_emerging_signals (
                    id SERIAL PRIMARY KEY,
                    skill_normalized TEXT UNIQUE NOT NULL,
                    skill_display TEXT NOT NULL,
                    domain TEXT DEFAULT 'AI & Data',
                    signal_source TEXT NOT NULL,
                    signal_score DECIMAL(5, 2) DEFAULT 50.0,
                    mention_count INTEGER DEFAULT 1,
                    sample_context TEXT,
                    esco_uri TEXT,
                    promoted_to_taxonomy BOOLEAN DEFAULT FALSE,
                    first_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cur.execute("CREATE INDEX IF NOT EXISTS idx_emerging_sig_score ON market_emerging_signals(signal_score DESC)")


        # 1) Employees Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS employees (
                id SERIAL PRIMARY KEY,
                employee_code TEXT UNIQUE,
                name TEXT NOT NULL,
                dob TEXT,
                contact_number TEXT,
                emergency_contact TEXT,
                email_id TEXT UNIQUE,
                doj TEXT, 
                team TEXT,
                designation TEXT,
                employment_type TEXT,
                reporting_manager TEXT,
                location TEXT,
                current_address TEXT,
                permanent_address TEXT,
                education_details JSONB,
                employment_status TEXT DEFAULT 'Active',
                photo_path TEXT,
                cv_path TEXT,
                id_proofs TEXT,
                pf_included TEXT,
                mediclaim_included TEXT,
                notes TEXT,
                bank_name TEXT,
                bank_account_no TEXT,
                pan_no TEXT,
                exit_date TEXT,
                exit_reason TEXT,
                clearance_status TEXT
            )
        ''')
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS first_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS middle_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS last_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS guardian_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS hr_approved INT DEFAULT 0")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS finance_approved INT DEFAULT 0")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS emergency_contact_first_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS emergency_contact_middle_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS emergency_contact_last_name TEXT")
        # 1.1) Skill Matrix Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS skill_matrix (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE ON DELETE CASCADE,
                candidate_name TEXT,
                primary_skillset TEXT,
                secondary_skillset TEXT,
                experience_years TEXT,
                cv_upload TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 1.4) Permission Templates (previously custom_roles)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS permission_templates (
                name TEXT PRIMARY KEY,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 1.5) Role Permissions Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS role_permissions (
                id SERIAL PRIMARY KEY,
                role TEXT NOT NULL,
                permission TEXT NOT NULL,
                is_allowed INTEGER DEFAULT 0,
                UNIQUE(role, permission)
            )
        ''')

        # 1.6) User Permissions Table (Overrides)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS user_permissions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                permission TEXT NOT NULL,
                is_allowed INTEGER DEFAULT 0,
                UNIQUE(user_id, permission)
            )
        ''')

        # 2) Users Table 
        cur.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                templates TEXT[],
                employee_code TEXT REFERENCES employees(employee_code) ON UPDATE CASCADE,
                is_active INTEGER DEFAULT 1,
                last_login TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                password_must_change INTEGER DEFAULT 0,
                password_changed_at TIMESTAMP,
                password_changed_by TEXT
            )
        ''')
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS roles TEXT[]")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS templates TEXT[]")
        
        # 2a) Password Reset Tokens Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id SERIAL PRIMARY KEY,
                email TEXT NOT NULL,
                token TEXT UNIQUE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP NOT NULL,
                used INTEGER DEFAULT 0,
                used_at TIMESTAMP,
                created_by TEXT,
                reset_type TEXT DEFAULT 'self'
            )
        ''')
        
        # 2b) Onboarding Invites Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS onboarding_invites (
                id SERIAL PRIMARY KEY,
                token TEXT UNIQUE NOT NULL,
                tenant_id TEXT NOT NULL DEFAULT 'public',
                email TEXT NOT NULL,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'Employee',
                department TEXT,
                designation TEXT,
                status TEXT DEFAULT 'Pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at TIMESTAMP
            )
        ''')
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS first_name TEXT")
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS middle_name TEXT")
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS last_name TEXT")
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS employee_code TEXT")
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS guardian_name TEXT")
        cur.execute("ALTER TABLE onboarding_invites ADD COLUMN IF NOT EXISTS doj TEXT")

        # 3) Talent Vault: Candidates Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidates (
                id SERIAL PRIMARY KEY,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                full_name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                phone TEXT,
                location TEXT,
                total_experience_years REAL DEFAULT 0,
                current_designation TEXT,
                resume_path TEXT,
                resume_url TEXT,
                linkedin_url TEXT,
                portfolio_url TEXT,
                source TEXT DEFAULT 'Manual',
                status TEXT DEFAULT 'New',
                ai_summary TEXT,
                certifications JSONB DEFAULT '[]'::jsonb,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                primary_skills TEXT[] DEFAULT '{}'::text[],
                secondary_skills TEXT[] DEFAULT '{}'::text[],
                tags TEXT[] DEFAULT '{}'::text[]
            )
        ''')
        # Migrations to alter table for existing databases
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS primary_skills TEXT[] DEFAULT '{}'::text[]")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS secondary_skills TEXT[] DEFAULT '{}'::text[]")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS tags TEXT[] DEFAULT '{}'::text[]")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_tags ON candidates USING GIN(tags)")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS manual_tags TEXT[] DEFAULT '{}'::text[]")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_manual_tags ON candidates USING GIN(manual_tags)")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS current_designation TEXT")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS first_name TEXT")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS middle_name TEXT")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS last_name TEXT")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS current_company")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS expected_salary")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS notice_period")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS availability")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS languages")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS achievements")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS projects")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS awards")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS publications")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS hobbies")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS work_authorization")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS github_url")
        cur.execute("ALTER TABLE candidates DROP COLUMN IF EXISTS skills")
        try:
            cur.execute("SAVEPOINT sp_candidate_vector;")
            cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS embedding vector(768)")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_embedding ON candidates USING hnsw (embedding vector_cosine_ops)")
            cur.execute("RELEASE SAVEPOINT sp_candidate_vector;")
        except Exception as e:
            cur.execute("ROLLBACK TO SAVEPOINT sp_candidate_vector;")
            logger.warning(f"Could not create candidate vector column/index: {e}")

        # 3.0.1) Skill Taxonomy
        cur.execute('''
            CREATE TABLE IF NOT EXISTS skill_taxonomy (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                normalized_name TEXT UNIQUE NOT NULL,
                category TEXT,
                aliases JSONB DEFAULT '[]'::jsonb,
                parent_id INTEGER REFERENCES skill_taxonomy(id),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("ALTER TABLE skill_taxonomy ADD COLUMN IF NOT EXISTS domain TEXT DEFAULT 'General'")
        cur.execute("ALTER TABLE skill_taxonomy ADD COLUMN IF NOT EXISTS source TEXT DEFAULT 'internal'")
        cur.execute("ALTER TABLE skill_taxonomy ADD COLUMN IF NOT EXISTS is_emerging BOOLEAN DEFAULT FALSE")

        # 3.0.2) Skill Graph Edges
        cur.execute('''
            CREATE TABLE IF NOT EXISTS skill_graph_edges (
                id SERIAL PRIMARY KEY,
                from_skill_id INTEGER NOT NULL REFERENCES skill_taxonomy(id),
                to_skill_id INTEGER NOT NULL REFERENCES skill_taxonomy(id),
                relation TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("ALTER TABLE skill_graph_edges ADD COLUMN IF NOT EXISTS weight DECIMAL(5, 4) DEFAULT 0.5000")
        cur.execute("ALTER TABLE skill_graph_edges ADD COLUMN IF NOT EXISTS evidence_count INTEGER DEFAULT 1")
        try:
            cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_skill_graph_unique ON skill_graph_edges(from_skill_id, to_skill_id, relation)")
        except Exception:
            pass

        # 3.0.2.a) Tenant Skill Demand Time-Series
        cur.execute('''
            CREATE TABLE IF NOT EXISTS skill_demand_timeseries (
                id SERIAL PRIMARY KEY,
                month_year VARCHAR(7) NOT NULL,
                skill_normalized TEXT NOT NULL,
                skill_display TEXT NOT NULL,
                category TEXT DEFAULT 'General',
                jd_demand_count INTEGER DEFAULT 0,
                jd_demand_share DECIMAL(7, 4) DEFAULT 0.0,
                candidate_supply_count INTEGER DEFAULT 0,
                hired_count INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(month_year, skill_normalized)
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_skill_ts_month ON skill_demand_timeseries(month_year)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_skill_ts_norm ON skill_demand_timeseries(skill_normalized)")

        # 3.0.2.b) Tenant Skill Forecasts Cache
        cur.execute('''
            CREATE TABLE IF NOT EXISTS skill_forecasts (
                id SERIAL PRIMARY KEY,
                skill_normalized TEXT NOT NULL,
                skill_display TEXT NOT NULL,
                category TEXT DEFAULT 'General',
                domain TEXT DEFAULT 'General',
                horizon_months INTEGER NOT NULL DEFAULT 6,
                current_supply INTEGER DEFAULT 0,
                internal_workforce_supply INTEGER DEFAULT 0,
                active_jd_demand INTEGER DEFAULT 0,
                current_demand_index DECIMAL(6, 2) DEFAULT 0.0,
                projected_demand_index DECIMAL(6, 2) DEFAULT 0.0,
                demand_delta_pct DECIMAL(6, 2) DEFAULT 0.0,
                market_velocity DECIMAL(6, 2) DEFAULT 0.0,
                internal_velocity DECIMAL(6, 2) DEFAULT 0.0,
                acceleration DECIMAL(6, 2) DEFAULT 0.0,
                scarcity_risk DECIMAL(5, 2) DEFAULT 0.0,
                trend_status TEXT DEFAULT 'stable',
                confidence_score DECIMAL(5, 2) DEFAULT 0.0,
                recommended_action TEXT DEFAULT 'buy',
                adjacent_supply_count INTEGER DEFAULT 0,
                forecast_series JSONB DEFAULT '[]'::jsonb,
                explanation TEXT,
                computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(skill_normalized, horizon_months)
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_skill_forecasts_horizon ON skill_forecasts(horizon_months)")

        # 3.0.3) Job Roles
        cur.execute('''
            CREATE TABLE IF NOT EXISTS job_roles (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                required_skills JSONB DEFAULT '[]'::jsonb,
                min_experience INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        cur.execute("ALTER TABLE job_roles ADD COLUMN IF NOT EXISTS education_requirements TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[]")
        cur.execute("ALTER TABLE job_roles ADD COLUMN IF NOT EXISTS careers_published BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS intake_source TEXT NOT NULL DEFAULT 'Manual'")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS received_at TIMESTAMP")
        cur.execute("UPDATE candidates SET received_at=COALESCE(created_at,CURRENT_TIMESTAMP) WHERE received_at IS NULL")
        cur.execute("ALTER TABLE candidates ALTER COLUMN received_at SET DEFAULT CURRENT_TIMESTAMP")
        cur.execute("ALTER TABLE candidates ALTER COLUMN received_at SET NOT NULL")
        # 3.0.3.b) Resume Folders (Sub-folders organized by month and role)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS resume_folders (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                month_year VARCHAR(7) NOT NULL,
                job_role_id INTEGER REFERENCES job_roles(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(month_year, name)
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_resume_folders_month ON resume_folders(month_year)")
        cur.execute("ALTER TABLE candidates ADD COLUMN IF NOT EXISTS folder_id INTEGER REFERENCES resume_folders(id) ON DELETE SET NULL")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_folder_id ON candidates(folder_id)")
        cur.execute("ALTER TABLE job_roles ADD COLUMN IF NOT EXISTS folder_id INTEGER REFERENCES resume_folders(id) ON DELETE SET NULL")

        # 3.0.3.a) Candidate Applications (Job-specific Tracking)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_applications (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                job_role_id INTEGER NOT NULL REFERENCES job_roles(id) ON DELETE CASCADE,
                status TEXT DEFAULT 'New',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(candidate_id, job_role_id)
            )
        ''')

        # 3.0.4) Candidate Skills (Structured)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_skills (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                skill_id INTEGER NOT NULL REFERENCES skill_taxonomy(id),
                level TEXT DEFAULT 'beginner',
                source TEXT DEFAULT 'resume',
                years_of_use INTEGER,
                evidence TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(candidate_id, skill_id)
            )
        ''')

        # 3.0.5) Candidate Invites
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_invites (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                job_role_id INTEGER NOT NULL REFERENCES job_roles(id) ON DELETE CASCADE,
                hr_user_id INTEGER REFERENCES users(id),
                temp_password_hash TEXT,
                email_sent_at TIMESTAMP,
                opened_at TIMESTAMP,
                logged_in_at TIMESTAMP,
                status TEXT DEFAULT 'sent',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 3.0.6) AI Scores
        cur.execute('''
            CREATE TABLE IF NOT EXISTS ai_scores (
                id SERIAL PRIMARY KEY,
                entity_type TEXT NOT NULL, -- candidate, employee
                entity_id INTEGER NOT NULL,
                job_role_id INTEGER REFERENCES job_roles(id) ON DELETE CASCADE,
                score_type TEXT NOT NULL,
                score DECIMAL(6, 2),
                reasoning TEXT,
                computed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 21) Assessments (Verify Module)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessments (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                type TEXT DEFAULT 'mcq',
                time_limit_minutes INTEGER,
                pass_score DECIMAL(5, 2) DEFAULT 70.0,
                shuffle_questions BOOLEAN DEFAULT FALSE,
                show_result_immediately BOOLEAN DEFAULT True,
                created_by INTEGER REFERENCES users(id),
                status TEXT DEFAULT 'draft',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 22) Assessment Questions
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessment_questions (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
                question_text TEXT NOT NULL,
                question_type TEXT NOT NULL,
                options JSONB,
                correct_answer TEXT,
                model_answer TEXT,
                starter_code TEXT,
                test_cases JSONB,
                programming_language TEXT,
                accepted_file_types TEXT,
                skill_id INTEGER REFERENCES skill_taxonomy(id),
                marks DECIMAL(6, 2) DEFAULT 1.0,
                order_index INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 23) Assessment Assignments
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessment_assignments (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER NOT NULL REFERENCES assessments(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                assigned_by INTEGER REFERENCES users(id),
                deadline TIMESTAMP,
                status TEXT DEFAULT 'pending',
                started_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 24) Assessment Results
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessment_results (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER NOT NULL REFERENCES assessments(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                answers JSONB,
                scores_per_question JSONB,
                score DECIMAL(5, 2),
                pass_status BOOLEAN,
                feedback TEXT,
                weak_skill_ids JSONB,
                time_taken_seconds INTEGER,
                submitted_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 25) Proctoring Flags
        cur.execute('''
            CREATE TABLE IF NOT EXISTS proctoring_flags (
                id SERIAL PRIMARY KEY,
                assessment_result_id INTEGER NOT NULL REFERENCES assessment_results(id) ON DELETE CASCADE,
                flag_type TEXT NOT NULL,
                details TEXT,
                flagged_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 26) Question Bank
        cur.execute('''
            CREATE TABLE IF NOT EXISTS question_bank (
                id SERIAL PRIMARY KEY,
                question_text TEXT NOT NULL,
                question_type VARCHAR(20) NOT NULL DEFAULT 'mcq',
                options JSONB,
                correct_answer TEXT,
                model_answer TEXT,
                starter_code TEXT,
                test_cases JSONB,
                programming_language VARCHAR(20),
                accepted_file_types VARCHAR(100),
                marks DECIMAL(6,2) DEFAULT 1.0,
                tags JSONB DEFAULT '[]'::jsonb,
                images JSONB DEFAULT '[]'::jsonb,
                topic TEXT DEFAULT NULL,
                is_deleted BOOLEAN DEFAULT FALSE,
                created_by INTEGER REFERENCES users(id),
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        ''')

        # 27) Forge Courses
        cur.execute('''
            CREATE TABLE IF NOT EXISTS forge_courses (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                target_skill_ids JSONB DEFAULT '[]'::jsonb,
                difficulty TEXT DEFAULT 'beginner',
                is_active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 28) Forge Enrollments
        cur.execute('''
            CREATE TABLE IF NOT EXISTS forge_enrollments (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL REFERENCES forge_courses(id) ON DELETE CASCADE,
                status TEXT DEFAULT 'enrolled',
                progress_percent INTEGER DEFAULT 0,
                enrolled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                enrolled_by TEXT DEFAULT 'auto'
            )
        ''')

        # 28.1) Forge Domains / Categories
        cur.execute('''
            CREATE TABLE IF NOT EXISTS course_domains (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                color TEXT DEFAULT '#7C3AED',
                icon TEXT DEFAULT 'Layers',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Seed default domains if empty
        cur.execute("SELECT COUNT(*) FROM course_domains")
        if cur.fetchone()[0] == 0:
            default_domains = [
                ('Security & Compliance', 'Corporate compliance, GDPR, and security standards', '#EF4444', 'ShieldCheck'),
                ('Engineering & Technology', 'Software development, cloud architecture, and systems', '#3B82F6', 'Cpu'),
                ('Leadership & Management', 'Executive management, leadership tracks, and strategy', '#10B981', 'Users'),
                ('Design & Product', 'UX/UI, product design, and creative workflows', '#8B5CF6', 'Layers'),
            ]
            for d_name, d_desc, d_color, d_icon in default_domains:
                cur.execute(
                    "INSERT INTO course_domains (name, description, color, icon) VALUES (%s, %s, %s, %s)",
                    (d_name, d_desc, d_color, d_icon)
                )

        # 28.2) Upgrade forge_courses with full Learning Central schema
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'draft'")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS instructor_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS domain_id INTEGER REFERENCES course_domains(id) ON DELETE SET NULL")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS category TEXT DEFAULT 'General'")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS scorm_package_path TEXT")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS scorm_entry_url TEXT")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS scorm_version TEXT DEFAULT '1.2'")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS scorm_mastery_score DECIMAL(5,2) DEFAULT 70.0")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS is_scorm BOOLEAN DEFAULT TRUE")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS is_featured BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS estimated_hours DECIMAL(5,1)")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS thumbnail_url TEXT")
        cur.execute("ALTER TABLE forge_courses ADD COLUMN IF NOT EXISTS skill_ids JSONB DEFAULT '[]'::jsonb")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fc_domain ON forge_courses(domain_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fc_status ON forge_courses(status)")

        # 28.3) Upgrade forge_enrollments with full Learning Central schema
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS triggered_by TEXT DEFAULT 'manual'")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS score DECIMAL(5,2)")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS deadline TIMESTAMP")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS assigned_by_id INTEGER REFERENCES users(id) ON DELETE SET NULL")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS last_accessed_at TIMESTAMP")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS completion_date TIMESTAMP")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS scorm_location TEXT")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS scorm_suspend_data TEXT")
        cur.execute("ALTER TABLE forge_enrollments ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fe_user_course ON forge_enrollments(user_id, course_id)")

        # 28.4) Course Sections
        cur.execute('''
            CREATE TABLE IF NOT EXISTS course_sections (
                id SERIAL PRIMARY KEY,
                course_id INTEGER NOT NULL REFERENCES forge_courses(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                order_index INTEGER DEFAULT 0,
                content_type TEXT NOT NULL DEFAULT 'article',
                content_url TEXT,
                content_markdown TEXT,
                duration_minutes INTEGER,
                pass_score DECIMAL(5,2) DEFAULT 50.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cs_course ON course_sections(course_id, order_index)")

        # 28.5) Section Quizzes
        cur.execute('''
            CREATE TABLE IF NOT EXISTS section_quizzes (
                id SERIAL PRIMARY KEY,
                section_id INTEGER NOT NULL REFERENCES course_sections(id) ON DELETE CASCADE,
                question_text TEXT NOT NULL,
                options JSONB,
                correct_answer TEXT NOT NULL,
                explanation TEXT,
                marks DECIMAL(5,2) DEFAULT 1.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 28.6) Learning Progress
        cur.execute('''
            CREATE TABLE IF NOT EXISTS learning_progress (
                id SERIAL PRIMARY KEY,
                enrollment_id INTEGER NOT NULL REFERENCES forge_enrollments(id) ON DELETE CASCADE,
                section_id INTEGER NOT NULL REFERENCES course_sections(id) ON DELETE CASCADE,
                completed BOOLEAN DEFAULT FALSE,
                completed_at TIMESTAMP,
                progress_percent DECIMAL(5,2) DEFAULT 0.0,
                video_progress_seconds INTEGER DEFAULT 0,
                quiz_score DECIMAL(5,2),
                scorm_progress_percent DECIMAL(5,2),
                scorm_score DECIMAL(5,2),
                scorm_status TEXT,
                scorm_location TEXT,
                scorm_suspend_data TEXT,
                last_scorm_commit_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(enrollment_id, section_id)
            )
        ''')

        # 28.7) Certificates
        cur.execute('''
            CREATE TABLE IF NOT EXISTS forge_certificates (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL REFERENCES forge_courses(id) ON DELETE CASCADE,
                enrollment_id INTEGER REFERENCES forge_enrollments(id) ON DELETE SET NULL,
                issued_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                verification_code TEXT UNIQUE NOT NULL,
                pdf_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id, course_id)
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fcert_code ON forge_certificates(verification_code)")

        # 28.8) Journeys
        cur.execute('''
            CREATE TABLE IF NOT EXISTS journeys (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        cur.execute('''
            CREATE TABLE IF NOT EXISTS journey_steps (
                id SERIAL PRIMARY KEY,
                journey_id INTEGER NOT NULL REFERENCES journeys(id) ON DELETE CASCADE,
                type TEXT NOT NULL CHECK(type IN ('verify', 'forge')),
                reference_id INTEGER NOT NULL,
                title TEXT,
                order_index INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_js_journey ON journey_steps(journey_id, order_index)")

        cur.execute('''
            CREATE TABLE IF NOT EXISTS journey_assignments (
                id SERIAL PRIMARY KEY,
                journey_id INTEGER NOT NULL REFERENCES journeys(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                assigned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                status TEXT DEFAULT 'pending',
                deadline TIMESTAMP,
                completed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ja_user ON journey_assignments(user_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ja_journey ON journey_assignments(journey_id)")

        # 28.9) Forge Course Requests (Employee Personal Course Request & Manager/Admin Approval)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS forge_course_requests (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                course_id INTEGER NOT NULL REFERENCES forge_courses(id) ON DELETE CASCADE,
                status TEXT DEFAULT 'pending',
                reason TEXT,
                requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                reviewed_at TIMESTAMP,
                review_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fcr_user_course ON forge_course_requests(user_id, course_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_fcr_status ON forge_course_requests(status)")


        # Alter Verify Tables for new features
        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS shuffle_questions BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS show_result_immediately BOOLEAN DEFAULT TRUE")
        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS type VARCHAR(20) DEFAULT 'mixed'")

        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS strike_count INTEGER DEFAULT 0")
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS terminated_by_proctor BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS custom_questions JSONB")
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ")
        # Proctoring config (strictness + feature toggles) stored per assignment
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS proctoring_config JSONB")
        # Resume count — incremented each time a candidate reopens a started test
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS resume_count INTEGER DEFAULT 0")

        cur.execute("ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS is_malpractice BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS weak_skill_ids JSONB DEFAULT '[]'::jsonb")
        cur.execute("ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS scores_per_question JSONB")
        cur.execute("ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS proctoring_flags JSONB DEFAULT '[]'::jsonb")

        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS tags JSONB DEFAULT '[]'::jsonb")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS images JSONB DEFAULT '[]'::jsonb")

        # Proctoring strikes — individual strike log (survives page reloads, tracks reason)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS proctoring_strikes (
                id SERIAL PRIMARY KEY,
                assignment_id INTEGER NOT NULL REFERENCES assessment_assignments(id) ON DELETE CASCADE,
                violation_name TEXT NOT NULL,
                flag_type TEXT DEFAULT 'proctoring_violation',
                strike_index INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 3.1) Candidate Experience (For AI Analysis)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_experience (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER REFERENCES candidates(id) ON DELETE CASCADE,
                company TEXT,
                designation TEXT,
                start_date TEXT,
                end_date TEXT,
                is_current BOOLEAN DEFAULT FALSE,
                description TEXT
            )
        ''')

        # 3.2) Candidate Education
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_education (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER REFERENCES candidates(id) ON DELETE CASCADE,
                institution TEXT,
                degree TEXT,
                field_of_study TEXT,
                start_date TEXT,
                end_date TEXT
            )
        ''')

        # 3.3) Candidate Notes
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_notes (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER REFERENCES candidates(id) ON DELETE CASCADE,
                author_name TEXT,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 3.4) Candidate Activity Log
        cur.execute('''
            CREATE TABLE IF NOT EXISTS candidate_activity_log (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER REFERENCES candidates(id) ON DELETE CASCADE,
                actor_name TEXT,
                action TEXT NOT NULL,
                detail TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 3.5) Candidate & Talent Vault Performance Indexes
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_created_at ON candidates(created_at DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_received_at_id ON candidates(received_at DESC, id DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_intake_received ON candidates(intake_source, received_at DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_created_id ON candidates(created_at DESC, id DESC)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidate_education_degree_normalized ON candidate_education ((regexp_replace(lower(coalesce(degree,'')), '[^a-z0-9]', '', 'g')), candidate_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_total_exp ON candidates(total_experience_years)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_status ON candidates(status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_location ON candidates(location)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_email_lower ON candidates(LOWER(email))")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_primary_skills ON candidates USING GIN(primary_skills)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidates_secondary_skills ON candidates USING GIN(secondary_skills)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidate_experience_cid ON candidate_experience(candidate_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidate_education_cid ON candidate_education(candidate_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidate_notes_cid ON candidate_notes(candidate_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_candidate_activity_cid ON candidate_activity_log(candidate_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cand_apps_cand_role ON candidate_applications(candidate_id, job_role_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cand_apps_role_status ON candidate_applications(job_role_id, status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_ai_scores_lookup ON ai_scores(entity_id, job_role_id, entity_type, score_type)")

        # 4) Assets Checklist Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assets (
                id SERIAL PRIMARY KEY,
                employee_code TEXT UNIQUE REFERENCES employees(employee_code) ON UPDATE CASCADE,
                ob_laptop INTEGER DEFAULT 0,
                ob_laptop_bag INTEGER DEFAULT 0,
                ob_headphones INTEGER DEFAULT 0,
                ob_mouse INTEGER DEFAULT 0,
                ob_extra_hardware INTEGER DEFAULT 0,
                ob_client_assets INTEGER DEFAULT 0,
                ob_id_card INTEGER DEFAULT 0,
                ob_email_access INTEGER DEFAULT 0,
                ob_groups INTEGER DEFAULT 0,
                ob_mediclaim INTEGER DEFAULT 0,
                ob_pf INTEGER DEFAULT 0,
                ob_remarks TEXT,
                cl_laptop INTEGER DEFAULT 0,
                cl_laptop_bag INTEGER DEFAULT 0,
                cl_headphones INTEGER DEFAULT 0,
                cl_mouse INTEGER DEFAULT 0,
                cl_extra_hardware INTEGER DEFAULT 0,
                cl_client_assets INTEGER DEFAULT 0,
                cl_id_card INTEGER DEFAULT 0,
                cl_email_access INTEGER DEFAULT 0,
                cl_groups INTEGER DEFAULT 0,
                cl_relieving_letter INTEGER DEFAULT 0,
                cl_remarks TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 5) HR Activity Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS hr_activity (
                id SERIAL PRIMARY KEY,
                employee_code TEXT,
                employee_name TEXT,
                training_assigned TEXT,
                training_date TEXT,
                training_duration TEXT,
                training_status TEXT,
                status TEXT,
                last_follow_up TEXT,
                program_id INTEGER
            )
        ''')
        
        # 5b) Training Library 
        cur.execute('''
            CREATE TABLE IF NOT EXISTS training_library (
                id SERIAL PRIMARY KEY,
                program_name TEXT NOT NULL,
                description TEXT,
                default_duration TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 6) Performance Table (Legacy)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS performance (
                id SERIAL PRIMARY KEY,
                employee_code TEXT,
                employee_name TEXT,
                monthly_check_in_notes TEXT,
                manager_feedback TEXT,
                improvement_areas TEXT,
                recognition_rewards TEXT
            )
        ''')

        # 7) KRA Library Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS kra_library (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                goal_name TEXT,
                description TEXT,
                weightage REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 8) KRA Assignments Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS kra_assignments (
                id SERIAL PRIMARY KEY,
                kra_id INTEGER NOT NULL REFERENCES kra_library(id),
                employee_code TEXT NOT NULL REFERENCES employees(employee_code),
                period TEXT,
                status TEXT DEFAULT 'Assigned',
                self_rating REAL,
                manager_rating REAL,
                final_score REAL,
                self_comment TEXT,
                manager_comment TEXT,
                assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 9) Employee Groups Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS employee_groups (
                id SERIAL PRIMARY KEY,
                group_name TEXT NOT NULL,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 10) Employee Group Members Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS employee_group_members (
                id SERIAL PRIMARY KEY,
                group_id INTEGER NOT NULL REFERENCES employee_groups(id),
                employee_code TEXT NOT NULL,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 11) Training Programs Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS training_programs (
                id SERIAL PRIMARY KEY,
                program_name TEXT NOT NULL,
                description TEXT,
                default_duration TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 12) Training Assignments Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS training_assignments (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code),
                program_id INTEGER NOT NULL REFERENCES training_programs(id),
                assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                status TEXT DEFAULT 'Assigned',
                completed_at TIMESTAMP
            )
        ''')

        # 13) Performance Assessments Table (Universal)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS performance_assessments (
                id SERIAL PRIMARY KEY,
                employee_code VARCHAR(255) NOT NULL,
                year INTEGER NOT NULL,
                period_type VARCHAR(50) NOT NULL,
                period_value VARCHAR(50) NOT NULL,
                status VARCHAR(50) DEFAULT 'Draft',
                entries JSONB DEFAULT '[]'::jsonb,
                total_score DOUBLE PRECISION DEFAULT 0,
                percentage DOUBLE PRECISION DEFAULT 0,
                tenant_id VARCHAR(255),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(employee_code, year, period_type, period_value)
            )
        ''')

        # 13) Audit Logs Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY,
                username TEXT,
                action TEXT NOT NULL,
                details TEXT,
                module TEXT DEFAULT 'system',
                ip_address TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS module TEXT DEFAULT 'system'")
        
        # 14) Notifications Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS notifications (
                id SERIAL PRIMARY KEY,
                employee_code TEXT,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                title TEXT,
                message TEXT,
                type TEXT,
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # 15) Employee Documents Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS employee_documents (
                id SERIAL PRIMARY KEY,
                employee_code TEXT,
                document_type TEXT,
                document_name TEXT,
                file_path TEXT,
                uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                uploaded_by TEXT
            )
        ''')

        # 16) Attendance Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS attendance (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE,
                date TEXT NOT NULL,
                clock_in TEXT,
                clock_out TEXT,
                clock_out_date TEXT,
                work_log TEXT,
                status TEXT DEFAULT 'Active',
                ip_address TEXT,
                UNIQUE(employee_code, date)
            )
        ''')

        # 16.1) Attendance Reminders Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS attendance_reminders (
                id SERIAL PRIMARY KEY,
                attendance_id INTEGER UNIQUE NOT NULL REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE CASCADE,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE ON DELETE CASCADE,
                last_reminder_sent TIMESTAMP NOT NULL,
                reminder_count INTEGER DEFAULT 0
            )
        ''')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_attendance_reminders_attendance_id ON attendance_reminders(attendance_id)')

        # 16.2) Attendance Corrections Table — Two-Track Model
        # correction_track: 'self_service' (applied immediately) or 'requested' (requires manager approval)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS attendance_corrections (
                id SERIAL PRIMARY KEY,
                attendance_id INTEGER REFERENCES attendance(id) ON UPDATE CASCADE ON DELETE SET NULL,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE ON DELETE CASCADE,
                date TEXT NOT NULL,
                clock_in TEXT,
                clock_out TEXT,
                clock_out_date TEXT,
                reason TEXT NOT NULL,
                status TEXT DEFAULT 'Pending',      -- 'Applied' (self-service) | 'Pending' | 'Approved' | 'Rejected' | 'Cancelled'
                correction_track TEXT DEFAULT 'requested',  -- 'self_service' | 'requested'
                rejection_reason TEXT,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                approved_by TEXT REFERENCES employees(employee_code) ON UPDATE CASCADE,
                approved_at TIMESTAMP
            )
        ''')
        # Migration: add new columns to existing table if upgrading
        cur.execute("""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                               WHERE table_name='attendance' AND column_name='clock_out_date' AND table_schema=current_schema()) THEN
                    ALTER TABLE attendance ADD COLUMN clock_out_date TEXT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                               WHERE table_name='attendance_corrections' AND column_name='clock_out_date' AND table_schema=current_schema()) THEN
                    ALTER TABLE attendance_corrections ADD COLUMN clock_out_date TEXT;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                               WHERE table_name='attendance_corrections' AND column_name='correction_track' AND table_schema=current_schema()) THEN
                    ALTER TABLE attendance_corrections ADD COLUMN correction_track TEXT DEFAULT 'requested';
                END IF;
            END$$;
        """)
        cur.execute('CREATE INDEX IF NOT EXISTS idx_attendance_corrections_emp_date ON attendance_corrections(employee_code, date)')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_attendance_corrections_track_status ON attendance_corrections(correction_track, status)')


        # 17) Leaves Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS leaves (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                duration_days REAL,
                start_day_type TEXT,
                end_day_type TEXT,
                leave_type TEXT NOT NULL,
                reason TEXT,
                status TEXT DEFAULT 'Pending',
                rejection_reason TEXT,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # 18) Leave Balances Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS leave_balances (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE,
                year INTEGER NOT NULL,
                total_leaves REAL DEFAULT 15,
                used_leaves REAL DEFAULT 0,
                extended_leaves REAL DEFAULT 0,
                UNIQUE(employee_code, year)
            )
        ''')

        # 18.1) Company Holidays Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS company_holidays (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                date TEXT NOT NULL,
                holiday_type TEXT DEFAULT 'regular_holiday',
                description TEXT,
                is_half_day BOOLEAN DEFAULT FALSE,
                created_by TEXT REFERENCES employees(employee_code) ON UPDATE CASCADE ON DELETE SET NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(date, name)
            )
        ''')
        # Ensure all columns exist even if table was created in an older revision
        cur.execute("ALTER TABLE company_holidays ADD COLUMN IF NOT EXISTS holiday_type TEXT DEFAULT 'regular_holiday'")
        cur.execute("ALTER TABLE company_holidays ADD COLUMN IF NOT EXISTS is_half_day BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE company_holidays ADD COLUMN IF NOT EXISTS description TEXT")
        cur.execute("ALTER TABLE company_holidays ADD COLUMN IF NOT EXISTS created_by TEXT")
        cur.execute("ALTER TABLE company_holidays ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")
        cur.execute('CREATE INDEX IF NOT EXISTS idx_company_holidays_date ON company_holidays(date)')
        cur.execute('CREATE INDEX IF NOT EXISTS idx_company_holidays_type ON company_holidays(holiday_type)')



        # 19) Payroll Records Table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS payroll_records (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL REFERENCES employees(employee_code) ON UPDATE CASCADE,
                pay_month INTEGER NOT NULL,
                pay_year INTEGER NOT NULL,
                pay_date TEXT,
                basic_salary NUMERIC(12,2) DEFAULT 0,
                hra NUMERIC(12,2) DEFAULT 0,
                special_allowance NUMERIC(12,2) DEFAULT 0,
                medical_insurance NUMERIC(12,2) DEFAULT 0,
                pf_employer_contribution NUMERIC(12,2) DEFAULT 0,
                travelling_reimbursement NUMERIC(12,2) DEFAULT 0,
                gross_ctc NUMERIC(12,2) DEFAULT 0,
                income_tax NUMERIC(12,2) DEFAULT 0,
                medical_deduction NUMERIC(12,2) DEFAULT 0,
                employer_pf NUMERIC(12,2) DEFAULT 0,
                employee_pf NUMERIC(12,2) DEFAULT 0,
                total_deductions NUMERIC(12,2) DEFAULT 0,
                net_in_hand NUMERIC(12,2) DEFAULT 0,
                uploaded_by TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(employee_code, pay_month, pay_year)
            )
        ''')

        # --- Forge (Learning Hub) Tables ---
        # 19.1) Courses
        cur.execute('''
            CREATE TABLE IF NOT EXISTS courses (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                thumbnail_url TEXT,
                author_id INTEGER REFERENCES users(id),
                status TEXT DEFAULT 'draft', -- draft, published, archived
                difficulty_level TEXT,
                estimated_hours REAL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 19.2) Course Sections (Modules/Chapters)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS course_sections (
                id SERIAL PRIMARY KEY,
                course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                order_index INTEGER DEFAULT 0,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 19.3) Lessons (Content within sections)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS lessons (
                id SERIAL PRIMARY KEY,
                section_id INTEGER NOT NULL REFERENCES course_sections(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                content_type TEXT NOT NULL, -- video, article, quiz
                content_url TEXT, -- S3 link or embedded link
                markdown_content TEXT,
                duration_minutes INTEGER DEFAULT 0,
                order_index INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 19.4) Course Enrollments
        cur.execute('''
            CREATE TABLE IF NOT EXISTS course_enrollments (
                id SERIAL PRIMARY KEY,
                course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                enrolled_by INTEGER REFERENCES users(id), -- If assigned by manager
                status TEXT DEFAULT 'enrolled', -- enrolled, in_progress, completed
                progress_percentage REAL DEFAULT 0.0,
                last_accessed_at TIMESTAMP,
                completed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(course_id, user_id)
            )
        ''')

        # 19.5) Certificates
        cur.execute('''
            CREATE TABLE IF NOT EXISTS certificates (
                id SERIAL PRIMARY KEY,
                enrollment_id INTEGER NOT NULL REFERENCES course_enrollments(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id),
                course_id INTEGER NOT NULL REFERENCES courses(id),
                issue_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                certificate_url TEXT,
                validation_code TEXT UNIQUE NOT NULL
            )
        ''')

        # 20) Quarterly Assessments
        cur.execute('''
            CREATE TABLE IF NOT EXISTS quarterly_assessments (
                id SERIAL PRIMARY KEY,
                employee_code TEXT,
                year INTEGER,
                quarter TEXT, -- Q1, Q2, Q3, Q4
                status TEXT DEFAULT 'Draft',
                total_score INTEGER DEFAULT 0,
                percentage REAL DEFAULT 0.0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(employee_code, year, quarter)
            )
        ''') 

        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessment_entries (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER REFERENCES quarterly_assessments(id),
                category TEXT,
                subcategory TEXT,
                self_score INTEGER DEFAULT 0,
                manager_score INTEGER DEFAULT 0,
                score INTEGER DEFAULT 0,
                manager_comment TEXT,
                employee_comment TEXT
            )
        ''')

        # --- Source Module Extensions ---

        # Offer Letters table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS offer_letters (
                id SERIAL PRIMARY KEY,
                candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                created_by INTEGER REFERENCES users(id),
                approved_by INTEGER REFERENCES users(id),
                role_title TEXT NOT NULL,
                salary TEXT NOT NULL,
                department TEXT,
                location TEXT,
                start_date TIMESTAMP,
                offer_content JSONB DEFAULT '{}'::jsonb,
                status TEXT DEFAULT 'pending',
                feedback TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Bulk Upload Jobs table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS bulk_upload_jobs (
                id SERIAL PRIMARY KEY,
                created_by INTEGER REFERENCES users(id),
                filename TEXT,
                total_files INTEGER DEFAULT 0,
                processed_files INTEGER DEFAULT 0,
                processed_details JSONB DEFAULT '[]'::jsonb,
                override_date TEXT,
                tags TEXT[] DEFAULT '{}'::text[],
                status TEXT DEFAULT 'pending',
                error_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Bulk Upload Job Items table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS bulk_upload_job_items (
                id SERIAL PRIMARY KEY,
                job_id INTEGER NOT NULL REFERENCES bulk_upload_jobs(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                file_hash TEXT,
                status TEXT DEFAULT 'pending',
                candidate_id INTEGER REFERENCES candidates(id),
                error_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Add status/tracking columns to candidate_invites if not exists
        cur.execute("ALTER TABLE candidate_invites ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'sent'")
        cur.execute("ALTER TABLE candidate_invites ADD COLUMN IF NOT EXISTS opened_at TIMESTAMP")
        cur.execute("ALTER TABLE candidate_invites ADD COLUMN IF NOT EXISTS logged_in_at TIMESTAMP")

        # Ensure CASCADE constraints on ai_scores and candidate_invites for job_role_id
        cur.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.table_constraints 
                    WHERE constraint_name = 'ai_scores_job_role_id_fkey' AND table_schema = current_schema()
                ) THEN
                    ALTER TABLE ai_scores DROP CONSTRAINT ai_scores_job_role_id_fkey;
                    ALTER TABLE ai_scores ADD CONSTRAINT ai_scores_job_role_id_fkey FOREIGN KEY (job_role_id) REFERENCES job_roles(id) ON DELETE CASCADE;
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.table_constraints 
                    WHERE constraint_name = 'candidate_invites_job_role_id_fkey' AND table_schema = current_schema()
                ) THEN
                    ALTER TABLE candidate_invites DROP CONSTRAINT candidate_invites_job_role_id_fkey;
                    ALTER TABLE candidate_invites ADD CONSTRAINT candidate_invites_job_role_id_fkey FOREIGN KEY (job_role_id) REFERENCES job_roles(id) ON DELETE CASCADE;
                END IF;
            END $$;
        """)

        # Employee table schema updates (added for onboarding/verification)
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS pf_included TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS mediclaim_included TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS notes TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS bank_name TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS bank_account_no TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS pan_no TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS ifsc_code TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS passbook_path TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS exit_date TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS exit_reason TEXT")
        cur.execute("ALTER TABLE employees ADD COLUMN IF NOT EXISTS clearance_status TEXT")

        # Self-service profile edit requests: an employee proposes changes to their
        # own profile, but nothing on the `employees` row changes until a reviewer
        # acts on the request (review/approve UI is separate follow-up work).
        cur.execute('''
            CREATE TABLE IF NOT EXISTS profile_edit_requests (
                id SERIAL PRIMARY KEY,
                employee_code TEXT NOT NULL,
                requested_fields JSONB NOT NULL,
                supporting_docs JSONB,
                notes TEXT,
                status TEXT DEFAULT 'Pending',
                reviewed_by TEXT,
                reviewed_at TIMESTAMP,
                review_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        # Lets the profile page show a one-time "your edits were rejected" banner
        # that the employee can dismiss, instead of it reappearing on every visit.
        cur.execute("ALTER TABLE profile_edit_requests ADD COLUMN IF NOT EXISTS acknowledged BOOLEAN DEFAULT FALSE")

        # Add extracted_text column to bulk_upload_job_items for pre-extracted resume text
        # This decouples text extraction (fast, CPU) from AI parsing (slow, API)
        cur.execute("ALTER TABLE bulk_upload_job_items ADD COLUMN IF NOT EXISTS extracted_text TEXT")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_bulk_items_status ON bulk_upload_job_items(status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_bulk_items_job_status ON bulk_upload_job_items(job_id, status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_bulk_items_file_hash ON bulk_upload_job_items(file_hash)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_bulk_jobs_status ON bulk_upload_jobs(status)")

        # --- Verify Module Extensions ---

        # Enrich assessments table for verify module
        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS org_id INTEGER")

        # Update assessment_results for malpractice detection
        cur.execute("ALTER TABLE assessment_results ADD COLUMN IF NOT EXISTS is_malpractice BOOLEAN DEFAULT FALSE")

        # Add custom_questions to assignments for AI variant support
        cur.execute("ALTER TABLE assessment_assignments ADD COLUMN IF NOT EXISTS custom_questions JSONB")

        # Assessment queries (candidate disputes)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS assessment_queries (
                id SERIAL PRIMARY KEY,
                assessment_id INTEGER REFERENCES assessments(id) ON DELETE CASCADE,
                assessment_result_id INTEGER REFERENCES assessment_results(id) ON DELETE CASCADE,
                user_id INTEGER REFERENCES users(id),
                subject TEXT,
                message TEXT NOT NULL,
                status TEXT DEFAULT 'open',
                response TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # --- New Bimonthly Report Log Table ---
        cur.execute('''
            CREATE TABLE IF NOT EXISTS bimonthly_report_log (
                id SERIAL PRIMARY KEY,
                year INTEGER NOT NULL,
                month INTEGER NOT NULL,
                cycle TEXT NOT NULL CHECK (cycle IN ('mid', 'end')),
                sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(year, month, cycle)
            )
        ''')

        # --- Weekly Attendance Dashboard Log Table ---
        cur.execute('''
            CREATE TABLE IF NOT EXISTS weekly_report_log (
                id SERIAL PRIMARY KEY,
                year INTEGER NOT NULL,
                iso_week INTEGER NOT NULL,
                sent_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(year, iso_week)
            )
        ''')

        # --- Per-Tenant Notification Settings Table ---
        cur.execute('''
            CREATE TABLE IF NOT EXISTS notification_settings (
                event_key TEXT PRIMARY KEY,
                email_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                in_app_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                recipient_roles TEXT[] NOT NULL DEFAULT '{}'::text[],
                custom_emails TEXT[] NOT NULL DEFAULT '{}'::text[],
                updated_by TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # --- Alterations and Indexes ---
        cur.execute("ALTER TABLE leaves ADD COLUMN IF NOT EXISTS is_retroactive BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE attendance_corrections ADD COLUMN IF NOT EXISTS correction_type TEXT")
        
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_attendance_corrections_unique_emp_date ON attendance_corrections(employee_code, date)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leaves_date ON leaves(employee_code, start_date, end_date)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_leaves_status ON leaves(status, start_date)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_attendance_date_status ON attendance(date, status)")

        cur.execute("ALTER TABLE assessments ADD COLUMN IF NOT EXISTS sections JSONB DEFAULT '[]'::jsonb")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS section_id TEXT")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS difficulty TEXT DEFAULT 'medium'")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS parent_id INTEGER")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS tags JSONB")
        cur.execute("ALTER TABLE assessment_questions ADD COLUMN IF NOT EXISTS images JSONB")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS override_date TEXT")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS folder_id INTEGER REFERENCES resume_folders(id) ON DELETE SET NULL")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS tags TEXT[] DEFAULT '{}'::text[]")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS manual_tags TEXT[] DEFAULT '{}'::text[]")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS tag_from_folders BOOLEAN DEFAULT FALSE")
        cur.execute("ALTER TABLE bulk_upload_jobs ADD COLUMN IF NOT EXISTS folder_tag_mode TEXT DEFAULT 'manual'")
        cur.execute("ALTER TABLE bulk_upload_job_items ADD COLUMN IF NOT EXISTS tags TEXT[] DEFAULT NULL")
        cur.execute("ALTER TABLE bulk_upload_job_items ADD COLUMN IF NOT EXISTS manual_tags TEXT[] DEFAULT NULL")

        # --- LexAI Module Tables ---
        cur.execute('''
            CREATE TABLE IF NOT EXISTS lexai_projects (
                id TEXT PRIMARY KEY,
                employee_code TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                title TEXT NOT NULL,
                business_unit TEXT,
                intake_data TEXT,
                extracted_content TEXT,
                design_doc TEXT,
                storyboard TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_projects_emp ON lexai_projects(employee_code)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_projects_tenant ON lexai_projects(tenant_id)")

        cur.execute('''
            CREATE TABLE IF NOT EXISTS lexai_chat_messages (
                id SERIAL PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES lexai_projects(id) ON DELETE CASCADE,
                type TEXT,
                role TEXT,
                content TEXT,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_chat_project ON lexai_chat_messages(project_id)")

        cur.execute('''
            CREATE TABLE IF NOT EXISTS lexai_folders (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                parent_id INTEGER REFERENCES lexai_folders(id) ON DELETE CASCADE,
                employee_code TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_folders_emp ON lexai_folders(employee_code)")

        cur.execute('''
            CREATE TABLE IF NOT EXISTS lexai_files (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                folder_id INTEGER REFERENCES lexai_folders(id) ON DELETE SET NULL,
                employee_code TEXT NOT NULL,
                file_type TEXT,
                file_path TEXT,
                file_size INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_files_emp ON lexai_files(employee_code)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_lexai_files_folder ON lexai_files(folder_id)")

        cur.execute('''
            CREATE TABLE IF NOT EXISTS source_settings (
                id INTEGER PRIMARY KEY DEFAULT 1,
                settings JSONB NOT NULL DEFAULT '{}'::jsonb,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Promote JD critical skills (preserving critical/required/preferred) and recalculate stale role_fit scores
        try:
            from backend.modules.source.services.ats_engine import (
                promote_critical_skills_from_jd,
                normalise_required_skills,
                calculate_role_fit,
                compute_resume_ats_score,
            )
            cur.execute("SELECT id, title, description, required_skills, min_experience, education_requirements FROM job_roles")
            role_rows = cur.fetchall()
            roles_by_id = {}
            for r_id, r_title, r_desc, r_skills, r_min_exp, r_edu in role_rows:
                merged = promote_critical_skills_from_jd(r_skills, description=r_desc or "")
                orig_norm = r_skills if isinstance(r_skills, list) else []
                if merged != orig_norm:
                    cur.execute(
                        "UPDATE job_roles SET required_skills = %s::jsonb, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
                        (json.dumps(merged), r_id),
                    )
                roles_by_id[r_id] = {
                    "id": r_id,
                    "title": r_title or "",
                    "description": r_desc or "",
                    "required_skills": merged,
                    "min_experience": r_min_exp or 0,
                    "education_requirements": r_edu or [],
                }

            from backend.modules.source.services.source_settings_service import normalize_scoring_config
            cur.execute("SELECT settings FROM source_settings WHERE id = 1")
            _ss_row = cur.fetchone()
            scoring_config = normalize_scoring_config((_ss_row[0] or {}).get("scoring") if _ss_row and isinstance(_ss_row[0], dict) else None, strict=False)
            cur.execute("""
                SELECT id, entity_id, job_role_id, reasoning
                FROM ai_scores
                WHERE entity_type = 'candidate' AND score_type = 'role_fit'
                  AND (reasoning IS NULL OR reasoning NOT LIKE '%"score_version": 4%')
            """)
            stale_scores = cur.fetchall()
            for score_id, cand_id, role_id, _ in stale_scores:
                role = roles_by_id.get(role_id)
                if not role:
                    continue
                cur.execute(
                    "SELECT primary_skills, secondary_skills, total_experience_years, location, ai_summary FROM candidates WHERE id = %s",
                    (cand_id,),
                )
                cand_row = cur.fetchone()
                if not cand_row:
                    continue
                p_skills, s_skills, exp_yrs, loc, ai_summary = cand_row
                primary = p_skills if isinstance(p_skills, list) else []
                secondary = s_skills if isinstance(s_skills, list) else []
                cand_skills = [{"name": s, "level": "expert"} for s in primary] + [{"name": s, "level": "intermediate"} for s in secondary]

                cur.execute("SELECT company, designation, description FROM candidate_experience WHERE candidate_id = %s", (cand_id,))
                exp_text = " ".join(f"{e[0] or ''} {e[1] or ''} {e[2] or ''}" for e in cur.fetchall())
                if ai_summary:
                    exp_text = f"{exp_text} {ai_summary}".strip()

                cur.execute("SELECT degree FROM candidate_education WHERE candidate_id = %s", (cand_id,))
                degrees = [{"degree": d[0]} for d in cur.fetchall() if d[0]]

                req_skills = normalise_required_skills(
                    role["required_skills"],
                    title=role["title"],
                    description=role["description"],
                )
                fit = calculate_role_fit(
                    cand_skills,
                    req_skills,
                    exp_years=float(exp_yrs or 0),
                    min_exp=float(role["min_experience"] or 0),
                    cand_experience_text=exp_text,
                    resume_ats_score=compute_resume_ats_score({
                        "skills": primary + secondary,
                        "total_experience_years": float(exp_yrs or 0),
                        "location": loc,
                    }),
                    education_requirements=role["education_requirements"],
                    candidate_education=degrees,
                    scoring_config=scoring_config,
                )
                new_reasoning = json.dumps({
                    "score_version": 4,
                    "config_sig": fit.get("config_sig"),
                    "education_score": fit.get("education_score"),
                    "experience_score": fit.get("experience_score"),
                    "matched": fit["matched_skills"],
                    "missing": fit["missing_skills"],
                    "partial": fit.get("partial_skills", []),
                    "critical_score": fit.get("critical_score"),
                    "required_score": fit.get("required_score"),
                    "preferred_score": fit.get("preferred_score"),
                    "critical_matched": fit.get("critical_matched", 0),
                    "critical_total": fit.get("critical_total", 0),
                    "required_matched": fit.get("required_matched", 0),
                    "required_total": fit.get("required_total", 0),
                    "preferred_matched": fit.get("preferred_matched", 0),
                    "preferred_total": fit.get("preferred_total", 0),
                })
                cur.execute(
                    "UPDATE ai_scores SET score = %s, reasoning = %s, computed_at = CURRENT_TIMESTAMP WHERE id = %s",
                    (fit["score"], new_reasoning, score_id),
                )
        except Exception as mig_err:
            logger.warning(f"Critical skills / ATS score migration notice in {schema_name}: {mig_err}")

        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"Failed to create tables in {schema_name}: {e}")
        raise e
    finally:
        cur.close()
        conn.close()

if __name__ == "__main__":
    create_tables()
