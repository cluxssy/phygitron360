# Phygitron 360 — Platform Enhancements

Planned architectural upgrades, cost estimates, and commercial metering notes organized by module.

---

## Talent Central

### 1. Hybrid Full-Context Candidate Search (2-Stage: Fast Recall → LLM Context Judge)

**Decision:** Adopt a **Hybrid 2-Stage Search** instead of pure vector embeddings alone or pure full-DB LLM scanning.

#### Problem with Current Search
1. **Bi-encoder embeddings (`gemini-embedding-001`) conflate adjacent roles:** Because embeddings compress an entire resume into a single 768-dim vector, roles sharing overlapping vocabulary (`SQL`, `Oracle`, `PostgreSQL`, `indexes`, `schemas`)—such as **Database Architect**, **Database Administrator (DBA)**, and **SQL Developer**—rank almost identically on cosine similarity despite having very different day-to-day responsibilities.
2. **Code-level widening reinforces the overlap:**
   - `backend/modules/source/services/candidate_search_parser.py` (`ROLE_SYNONYMS`) and `backend/modules/source/repositories/candidate_repo.py` widen SQL/database role searches into broad `%sql%`, `%database%`, `%mysql%`, `%postgresql%`, and `%oracle%` skill filters.
   - `candidate_repo.py` also adds a hardcoded `+30` ranking bonus for `sql` / `database` / `mysql` skills.
   - `parse_search_query_with_ai()` exists in `candidate_search_parser.py` but is not wired into `CandidateService.search_candidates()` or `CandidateRepository.search_candidates()`.
3. **Why pure full-DB LLM scanning is not viable:** Sending all 1,000–10,000+ candidate profiles per search introduces 4–15s+ latency, high API cost (~$76–$250+ per 1,000 searches at 3k–10k resumes without caching), "lost-in-the-middle" recall drops, and breaks SQL `COUNT(*)` / `LIMIT` / `OFFSET` pagination.

#### Target Hybrid Architecture
* **Stage 1 — NLP Query Parsing + Fast Recall (`pgvector` + PostgreSQL SQL, top 50–100):**
  - Wire `parse_search_query()` (LLM query parser with rule-based regex fallback for simple queries and `429` outages) into `CandidateService.search_candidates()`.
  - Fix existing parser/repo gaps:
    - Consume `location`, `include_skills`, and `exclude_skills` from `parsed_query` inside `candidate_repo.py`.
    - Fix `parse_search_query_with_ai()` result validation so queries containing only `roles`, `min_exp`, `max_exp`, or `location` are accepted.
    - Refine `ROLE_SYNONYMS` and remove the hardcoded SQL/database ranking bonus in `candidate_repo.py`.
  - Keep `pgvector` HNSW + SQL hard filters as the fast recall layer to narrow thousands of resumes down to the top 50–100 plausible matches.
* **Stage 2 — LLM Full-Context Judge / Reranker (Top 50–100 candidates):**
  - Pass each Stage-1 candidate's full context (`current_designation`, `ai_summary`, `primary_skills`, and `candidate_experience` roles + `description`) in parallel batches (~25 candidates/call) to an LLM with strict role-boundary scoring instructions (e.g., separating **DBA** ops/backups/HA from **DB Architect** schema/sharding/data modeling from **SQL Developer** queries/stored procedures/ETL).
  - *Optional ingestion enhancement:* Extract a normalized `primary_role_track` / functional focus once during resume parsing in `PARSE_RESUME_SYSTEM` (`backend/common/services/ai/agents.py`) for negligible extra cost.

#### UX & Cost Guardrails
1. **Separate keystroke search from AI Context Search:** Keep the 300ms typing debounce in `frontend/src/modules/source/pages/SourceDashboard.jsx` and `frontend/src/modules/source/pages/ResumeRepo.jsx` hitting zero-cost SQL/`pgvector`, and trigger the Stage-2 LLM context judge only on **Enter / explicit search submit** (or an "AI Context Search" toggle).
2. **Result caching:** Cache `(tenant_id, query, filter_hash)` search results for 10–15 minutes so pagination (`Next Page`), sorting toggles, or view changes do not re-trigger LLM calls or double-charge tenants.
3. **Graceful fallback:** On quota exhaustion (`429`) or when a tenant reaches their monthly AI search cap, automatically fall back to Stage-1 SQL + `pgvector` results.

#### Reference Cost Estimates (2-Stage Hybrid, Paid Tier)
Assuming ~250 tokens per candidate profile (Stage 2 reranking top 50–100 candidates):
* **`gemini-2.5-flash-lite`** ($0.10/1M in, $0.40/1M out): **~$0.0016–$0.0031 / search** (**~$1.55–$3.10 per 1,000 searches**)
* **`gemini-3.1-flash-lite`** ($0.25/1M in, $1.50/1M out): **~$0.0043–$0.0085 / search** (**~$4.25–$8.50 per 1,000 searches**)
* **`gemini-2.5-flash`** ($0.30/1M in, $2.50/1M out — highest accuracy on subtle role nuances): **~$0.0055–$0.0110 / search** (**~$5.50–$11.00 per 1,000 searches**)
* *(Alternative cross-encoder rerankers: Cohere Rerank 3.5 at $2.00 per 1,000 searches up to 100 docs; Voyage `rerank-2` at ~$1.25 per 1,000 searches.)*

---

## Superadmin & Tenant Billing

### 1. Per-Tenant AI Usage Metering & Quota Controls

Currently, `AIService` (`backend/common/services/ai/base.py`) and `candidate_embedding_service.py` share global API keys without tenant-level token/search tracking, while `SuperadminDashboard.jsx` only shows record counts (`Employees`, `Candidates`, `Users`) and a placeholder **License Lab** tab.

#### Required Implementation
1. **Usage Metering Table (`public.ai_usage_logs` / monthly rollup):**
   - Record `tenant_id`, `user_id`, `feature` (`talent_search_nlp`, `talent_search_rerank`, `resume_parse`, `ats_score`, `embedding`), `provider`, `model`, `input_tokens`, `output_tokens`, `cached_tokens`, `estimated_cost_usd`, and `created_at`.
2. **Token Capture in `AIService` & Embedding Service:**
   - Capture `usage_metadata` (Gemini SDK/REST) and `usage` (Groq/OpenAI) on every AI call and attribute it to the calling `tenant_id`.
3. **Tenant Quota Enforcement:**
   - Store monthly limits and top-up credits (`ai_search_monthly_limit`, `extra_ai_credits`, `allow_overage`) in `public.tenants.settings` (or dedicated columns).
   - Check remaining allowance before running Stage-2 LLM context search; gracefully degrade to SQL/`pgvector` if capped.
4. **Superadmin Visibility (`frontend/src/modules/admin/pages/SuperadminDashboard.jsx`):**
   - Surface per-tenant metrics inside **Manage Ops** and **License Lab**: AI searches used vs. limit, resumes parsed, raw API COGS ($) vs. billed revenue/margin, and quick actions to adjust plan quotas or grant credit top-ups.

### 2. Recommended Tenant Pricing Structure (Superadmin Plans)

Bill customers by **included monthly AI Context Searches (or unified AI Credits)** rather than raw tokens, targeting **80–95% gross margin** over raw AI search COGS:

| Plan (`tenants.plan`) | Suggested Price | Included Monthly AI Context Searches | Est. Max AI Search COGS | Target AI Gross Margin |
| :--- | :--- | :--- | :--- | :--- |
| **`starter` (Trial)** | Free (7–14 days) | **100–150 searches** (unlimited basic SQL/keyword search) | ~$0.30–$1.50 | Hard cap prevents abuse |
| **`growth` (Standard)** | **$99–$199 / mo** *(₹7,999–₹14,999 / mo)* | **1,500–2,000 searches / mo** | ~$3–$17 / mo | ~85–95% |
| **`enterprise`** | **$399–$799+ / mo** *(₹30,000–₹65,000+ / mo)* | **8,000–10,000 searches / mo** *(fair-use cap)* | ~$16–$85 / mo | ~80–95% |
| **Top-Up / Overage Pack** | **$20 per +1,000 searches** *(₹1,500–₹2,000)* | **+1,000 AI Context Searches** (~$0.02 / search) | ~$2–$8.50 | ~60–90% |
