import logging
import json
from typing import List, Dict, Any, Optional

from backend.modules.verify.repositories.question_bank_repo import QuestionBankRepository
from backend.common.services.ai.agents import AIAgents

logger = logging.getLogger(__name__)

class QuestionBankService:
    def __init__(self, tenant_id: str = 'public'):
        self.tenant_id = tenant_id
        self.repo = QuestionBankRepository(tenant_id)
        self.ai = AIAgents()

    def create_question(self, data: Dict[str, Any]) -> int:
        return self.repo.create_question(data)

    def update_question(self, question_id: int, data: Dict[str, Any]) -> bool:
        return self.repo.update_question(question_id, data)

    def delete_question(self, question_id: int) -> bool:
        return self.repo.delete_question(question_id)

    def list_questions(self, tags: Optional[List[str]] = None, q_type: Optional[str] = None, topic: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.list_questions(tags, q_type, topic, search)

    def get_question_by_id(self, question_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_question_by_id(question_id)

    async def import_from_text(self, text: str, created_by: int, topic: Optional[str] = None, default_tags: Optional[List[str]] = None) -> int:
        """Parse text using AI to extract questions and save them to the bank."""
        system_prompt = """You are an AI assessment generator.
Extract all questions from the given text.
For each question, determine its type (mcq, mcq_multi, written, coding).
- For `mcq` and `mcq_multi`, extract `options` and identify the `correct_answer` (for mcq_multi, use a JSON string array like '["A", "C"]').
- For `written`, write a comprehensive `model_answer` that can be used as a grading rubric.
- For `coding`, deduce the `programming_language` (default to 'python' if unclear), generate `starter_code` (e.g., a function definition), and create robust `test_cases` as an array of objects: [{"input": "...", "expected_output": "..."}].
- Generate 2-4 descriptive topic or skill tags (e.g. ["python", "algorithms", "data-structures"]).

Respond ONLY with a JSON array of question objects matching this structure:
{
  "questions": [
    {
      "question_text": "string",
      "question_type": "mcq|mcq_multi|written|coding",
      "options": ["A", "B", "C", "D"],
      "correct_answer": "A",
      "model_answer": "...",
      "starter_code": "def solve():\\n    pass",
      "test_cases": [{"input": "1, 2", "expected_output": "3"}],
      "programming_language": "python",
      "marks": 1.0,
      "tags": ["tag1", "tag2"]
    }
  ]
}
"""
        result = await self.ai.ai.generate_json(text, system_prompt)
        
        if isinstance(result, list):
            questions = result
        else:
            questions = result.get("questions", [])
        
        count = 0
        for q in questions:
            q["created_by"] = created_by
            if topic:
                q["topic"] = topic
            q_tags = q.get("tags", [])
            if isinstance(q_tags, str):
                try: q_tags = json.loads(q_tags)
                except Exception: q_tags = [t.strip() for t in q_tags.split(",") if t.strip()]
            if not isinstance(q_tags, list):
                q_tags = []
            if default_tags:
                q_tags.extend(default_tags)
            
            clean_tags = []
            for t in q_tags:
                st = str(t).strip()
                if st and st.lower() not in ("extracted", "extracted_tag", "none", "null") and st not in clean_tags:
                    clean_tags.append(st)
            q["tags"] = clean_tags
                
            self.repo.create_question(q)
            count += 1
            
        return count

    async def import_from_url(self, url: str, created_by: int, topic: Optional[str] = None, default_tags: Optional[List[str]] = None) -> int:
        from backend.modules.verify.services.url_import_utils import (
            extract_leetcode_slug,
            extract_plain_text_from_html,
            fetch_leetcode_question_data,
            leetcode_payload_to_question,
            safe_fetch_html,
        )

        title_slug = extract_leetcode_slug(url)
        if title_slug:
            qdata = await fetch_leetcode_question_data(title_slug)
            if qdata and qdata.get("content"):
                question = leetcode_payload_to_question(qdata, title_slug, tags=default_tags, topic=topic)
                question["created_by"] = created_by
                self.repo.create_question(question)
                return 1

        html = await safe_fetch_html(url, timeout=15.0)
        text = extract_plain_text_from_html(html, max_chars=15000)
        return await self.import_from_text(text, created_by, topic, default_tags)
