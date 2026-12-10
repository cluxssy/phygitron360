import unittest
from backend.modules.source.services.ats_engine import (
    calculate_role_fit,
    clean_extracted_skills,
    merge_and_dedupe_role_skills,
    promote_critical_skills_from_jd,
)
from backend.modules.source.services.education_filters import degree_keys, extract_education_from_text
from backend.modules.source.services.source_settings_service import (
    DEFAULT_CAREERS_BRANDING,
    DEFAULT_EDUCATION_OPTIONS,
    DEFAULT_SCORING_CONFIG,
    normalize_careers_branding,
    normalize_scoring_config,
    normalize_settings_payload,
    scoring_signature,
)


class RecruitmentUpgradeTests(unittest.TestCase):
    def test_alias(self):
        self.assertTrue(degree_keys('B.Tech') & degree_keys('Bachelor of Technology'))
        self.assertTrue(degree_keys('M.Tech in Computer Science') & degree_keys('M.Tech'))
        self.assertTrue(degree_keys('Any bachelor degree') & degree_keys('B.Tech'))

    def test_extract_education_from_text_no_false_positives(self):
        text = "She will be here with me. Holds a B.Tech in CS and MBA."
        degs = [d["degree"] for d in extract_education_from_text(text)]
        self.assertIn("B.Tech", degs)
        self.assertIn("MBA", degs)
        self.assertNotIn("B.E.", degs)
        self.assertNotIn("M.E.", degs)

    def test_education_only(self):
        result = calculate_role_fit(
            [], [],
            education_requirements=['B.Tech'],
            candidate_education=[{'degree': 'Bachelor of Technology'}],
        )
        self.assertEqual(result['score'], 100.0)

    def test_experience_only(self):
        self.assertEqual(calculate_role_fit([], [], exp_years=1.5, min_exp=3)['score'], 50.0)

    def test_missing_education(self):
        self.assertEqual(calculate_role_fit([], [], education_requirements=['MBA'])['score'], 0.0)

    def test_no_requirements(self):
        self.assertEqual(calculate_role_fit([], [])['score'], 0.0)

    def test_full_5_component_weights_35_25_10_15_15(self):
        # Critical: 1/1 = 100% (weight 35)
        # Required: 1/1 = 100% (weight 25)
        # Preferred: 0/1 = 0% (weight 10)
        # Education: 100% (weight 15)
        # Experience: 2/4 = 50% (weight 15)
        # Expected: 35 + 25 + 0 + 15 + 7.5 = 82.5
        req_skills = [
            {"skill": "Python", "level": "critical"},
            {"skill": "FastAPI", "level": "required"},
            {"skill": "Docker", "level": "preferred"},
        ]
        cand_skills = [{"name": "Python"}, {"name": "FastAPI"}]
        result = calculate_role_fit(
            cand_skills,
            req_skills,
            exp_years=2.0,
            min_exp=4.0,
            education_requirements=["B.Tech"],
            candidate_education=[{"degree": "B.Tech"}],
        )
        self.assertEqual(result["critical_score"], 100.0)
        self.assertEqual(result["required_score"], 100.0)
        self.assertEqual(result["preferred_score"], 0.0)
        self.assertEqual(result["education_score"], 100.0)
        self.assertEqual(result["experience_score"], 50.0)
        self.assertEqual(result["score"], 82.5)

    def test_proportional_redistribution_when_unspecified(self):
        # Only Required (25) and Preferred (10) specified -> active weight sum = 35
        # Required: 100%, Preferred: 0% -> (100*25 + 0*10) / 35 = 71.4
        req_skills = [
            {"skill": "Python", "level": "required"},
            {"skill": "Docker", "level": "preferred"},
        ]
        result = calculate_role_fit([{"name": "Python"}], req_skills)
        self.assertIsNone(result["critical_score"])
        self.assertIsNone(result["education_score"])
        self.assertIsNone(result["experience_score"])
        self.assertEqual(result["score"], 71.4)

    def test_promote_critical_skills_from_jd_and_dedupe(self):
        jd = "Python is a must for this backend role. FastAPI is required. Docker is nice to have."
        raw = [
            {"skill": "Python", "level": "required"},
            {"skill": "python", "level": "preferred"},
            {"skill": "FastAPI", "level": "required"},
            {"skill": "Docker", "level": "preferred"},
        ]
        promoted = promote_critical_skills_from_jd(raw, description=jd)
        by_name = {s["skill"].lower(): s["level"] for s in promoted}
        self.assertEqual(len(promoted), 3)
        self.assertEqual(by_name["python"], "critical")
        self.assertEqual(by_name["fastapi"], "required")
        self.assertEqual(by_name["docker"], "preferred")

    def test_custom_scoring_config_enable_disable_and_weights(self):
        # Disable preferred & education; use Critical 60%, Required 20%, Experience 20%
        custom_cfg = {
            "critical":   {"enabled": True, "weight": 60},
            "required":   {"enabled": True, "weight": 20},
            "preferred":  {"enabled": False, "weight": 0},
            "education":  {"enabled": False, "weight": 0},
            "experience": {"enabled": True, "weight": 20},
        }
        norm = normalize_scoring_config(custom_cfg, strict=True)
        self.assertEqual(norm["critical"]["weight"], 60.0)
        self.assertFalse(norm["preferred"]["enabled"])

        req_skills = [
            {"skill": "Python", "level": "critical"},
            {"skill": "FastAPI", "level": "required"},
            {"skill": "Docker", "level": "preferred"},
        ]
        # Candidate has Python (100% crit), misses FastAPI (0% req), has Docker (ignored because disabled),
        # misses B.Tech (ignored because disabled), has 2/4 yrs exp (50% exp).
        # Expected: 100*0.60 + 0*0.20 + 50*0.20 = 60 + 0 + 10 = 70.0
        result = calculate_role_fit(
            [{"name": "Python"}, {"name": "Docker"}],
            req_skills,
            exp_years=2.0,
            min_exp=4.0,
            education_requirements=["B.Tech"],
            candidate_education=[],
            scoring_config=norm,
        )
        self.assertEqual(result["score"], 70.0)
        self.assertEqual(result["config_sig"], scoring_signature(norm))

    def test_scoring_config_validation_rejects_bad_totals_or_all_disabled(self):
        with self.assertRaises(ValueError):
            normalize_scoring_config({
                "critical": {"enabled": True, "weight": 50},
                "required": {"enabled": True, "weight": 20},
                "preferred": {"enabled": False, "weight": 10},
                "education": {"enabled": False, "weight": 10},
                "experience": {"enabled": False, "weight": 10},
            }, strict=True)
        with self.assertRaises(ValueError):
            normalize_scoring_config({
                k: {"enabled": False, "weight": 20} for k in DEFAULT_SCORING_CONFIG
            }, strict=True)

    def test_settings_payload_defaults_and_deduped_education(self):
        norm = normalize_settings_payload({
            "education_options": ["B.Tech", "b.tech", "CA", "  "],
            "auto_apply_role_filters": False,
        }, strict=True)
        self.assertEqual(norm["education_options"], ["B.Tech", "CA"])
        self.assertFalse(norm["auto_apply_role_filters"])
        self.assertEqual(norm["scoring"], DEFAULT_SCORING_CONFIG)
        self.assertIn("B.Tech", DEFAULT_EDUCATION_OPTIONS)

    def test_clean_extracted_skills_strips_prose_and_splits(self):
        raw = [
            {"skill": "Strong electrical and control system engineering capabilities", "level": "required"},
            {"skill": "Proficiency in Allen-Bradley PLC and HMI applications, including", "level": "critical"},
            {"skill": "Knowledge of enterprise and control network communications", "level": "required"},
            {"skill": "CI/CD", "level": "preferred"},
        ]
        cleaned = clean_extracted_skills(raw)
        by_skill = {item["skill"]: item["level"] for item in cleaned}
        self.assertEqual(by_skill.get("Allen-Bradley PLC"), "critical")
        self.assertEqual(by_skill.get("HMI"), "critical")
        self.assertEqual(by_skill.get("CI/CD"), "preferred")
        self.assertIn("Electrical Engineering", by_skill)
        self.assertIn("Control System Engineering", by_skill)
        self.assertIn("Control Network Communications", by_skill)
        for s in by_skill:
            self.assertNotIn("including", s.lower())
            self.assertNotIn("proficiency", s.lower())
            self.assertNotIn("capabilities", s.lower())

    def test_careers_branding_defaults_and_validation(self):
        defaults = normalize_careers_branding({})
        self.assertEqual(defaults["template"], "mosaic")
        self.assertEqual(defaults["accent_color"], DEFAULT_CAREERS_BRANDING["accent_color"])
        self.assertEqual(len(defaults["values"]), 4)
        self.assertTrue(defaults["show_values_section"])
        self.assertTrue(defaults["show_powered_by"])

        for tpl in ("mosaic", "minimal", "gradient", "split", "board"):
            custom_tpl = normalize_careers_branding({"template": tpl}, strict=True)
            self.assertEqual(custom_tpl["template"], tpl)

        custom = normalize_careers_branding({
            "template": "gradient",
            "brand_name": "Acme Robotics",
            "logo_url": "https://cdn.acme.com/logo.png",
            "accent_color": "#2563EB",
            "show_values_section": False,
            "show_powered_by": False,
        }, strict=True)
        self.assertEqual(custom["template"], "gradient")
        self.assertEqual(custom["brand_name"], "Acme Robotics")
        self.assertEqual(custom["accent_color"], "#2563eb")
        self.assertFalse(custom["show_values_section"])
        self.assertFalse(custom["show_powered_by"])

        with self.assertRaises(ValueError):
            normalize_careers_branding({"template": "unknown_tpl"}, strict=True)
        with self.assertRaises(ValueError):
            normalize_careers_branding({"accent_color": "red"}, strict=True)
        with self.assertRaises(ValueError):
            normalize_careers_branding({"logo_url": "javascript:alert(1)"}, strict=True)


if __name__ == '__main__':
    unittest.main()
