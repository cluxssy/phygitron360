-- ============================================================
-- PHYGITRON360 — Assessment Central Hardening Migration
-- Generated: 2026-12-10
-- Safe to run on production: idempotent (IF NOT EXISTS / DO NOTHING)
-- Run against EVERY tenant schema + public schema
-- ============================================================

-- 1. Adaptive assessment flag & assignment linkage / extra proctor time
ALTER TABLE assessments
    ADD COLUMN IF NOT EXISTS is_adaptive BOOLEAN DEFAULT FALSE;

ALTER TABLE assessment_assignments
    ADD COLUMN IF NOT EXISTS extra_time_seconds INTEGER DEFAULT 0;

-- 2. Link assessment_results back to specific assessment_assignments (retake tracking)
ALTER TABLE assessment_results
    ADD COLUMN IF NOT EXISTS assignment_id INTEGER
    REFERENCES assessment_assignments(id) ON DELETE SET NULL;

-- 2. Useful indexes for submission lookup & analytics queries
CREATE INDEX IF NOT EXISTS idx_assessment_results_asm_user
    ON assessment_results(assessment_id, user_id);

CREATE INDEX IF NOT EXISTS idx_assessment_results_assignment_id
    ON assessment_results(assignment_id);

CREATE INDEX IF NOT EXISTS idx_assessment_assignments_user
    ON assessment_assignments(user_id, assessment_id);

-- 3. Non-destructive seed granting employees verify module access
--    Respects existing admin overrides in role_permissions
INSERT INTO role_permissions (role, permission, is_allowed)
VALUES ('employee', 'module.verify.access', 1)
ON CONFLICT (role, permission) DO NOTHING;
