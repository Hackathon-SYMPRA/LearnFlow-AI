import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional

import google.generativeai as genai
from groq import AsyncGroq

from app.core.config import settings
from app.core.llm_safety import (
    ANTI_INJECTION_SYSTEM_RULE,
    build_preference_instructions,
    sanitize_prompt_input,
    wrap_untrusted,
)

logger = logging.getLogger(__name__)

_DEVANAGARI_LANGS = {"marathi", "hindi", "sanskrit", "nepali"}


def _script_reminder(language: Optional[str]) -> str:
    if not language or language.lower() == "english":
        return ""
    if language.lower() in _DEVANAGARI_LANGS:
        return f"\n\n[CRITICAL REMINDER: You MUST respond ENTIRELY in {language} in Devanagari script. Do NOT use English sentences.]"
    return f"\n\n[CRITICAL REMINDER: You MUST respond ENTIRELY in {language} using its native script. Do NOT use English sentences.]"


def _format_image_url(img_b64: str) -> str:
    if img_b64.startswith("data:image/"):
        return img_b64
    if "," in img_b64:
        img_b64 = img_b64.split(",", 1)[1]
    return f"data:image/jpeg;base64,{img_b64}"


class AIGenerator:
    def __init__(self):
        self.client = AsyncGroq(api_key=settings.GROQ_API_KEY, timeout=30.0) if settings.GROQ_API_KEY else None
        self.text_model = "openai/gpt-oss-20b"
        self.vision_model = "meta-llama/llama-4-scout-17b-16e-instruct"

    async def _gemini_fallback(
        self,
        messages: List[Dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        json_mode: bool = False,
    ) -> str:
        """Automatic Groq -> Google Gemini LLM fallback (G11 / M04-Q24)."""
        if not settings.GEMINI_API_KEY:
            raise RuntimeError("Gemini fallback unavailable: GEMINI_API_KEY not configured")
        genai.configure(api_key=settings.GEMINI_API_KEY)
        parts: List[str] = []
        for msg in messages:
            role = msg.get("role", "user").upper()
            content = msg.get("content", "")
            if isinstance(content, list):
                text_bits = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
                content = "\n".join(text_bits)
            parts.append(f"[{role}]\n{content}")
        joined = "\n\n".join(parts)

        def _invoke():
            for model_name in ("gemini-2.0-flash", "gemini-1.5-flash"):
                try:
                    gen_cfg: Dict[str, Any] = {
                        "temperature": temperature,
                        "max_output_tokens": max_tokens,
                    }
                    if json_mode:
                        gen_cfg["response_mime_type"] = "application/json"
                    model = genai.GenerativeModel(model_name)
                    res = model.generate_content(joined, generation_config=gen_cfg)
                    if res and getattr(res, "text", None):
                        return res.text.strip()
                except Exception as exc:
                    logger.warning(f"Gemini fallback model {model_name} failed: {exc}")
            raise RuntimeError("All Gemini fallback models failed")

        return await asyncio.to_thread(_invoke)

    async def _create_completion(
        self,
        messages: List[Dict],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        response_format: dict = None,
        models: Optional[List[str]] = None,
    ) -> str:
        models_to_try = models or [
            "openai/gpt-oss-20b",
            "llama-3.3-70b-versatile",
            "groq/compound",
            "qwen/qwen3.6-27b",
            "groq/compound-mini",
        ]
        json_capable = {"openai/gpt-oss-20b", "llama-3.3-70b-versatile"}
        last_error = None
        if self.client:
            for model in models_to_try:
                try:
                    kwargs: Dict[str, Any] = {
                        "model": model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "timeout": 30.0,
                    }
                    if response_format and model in json_capable:
                        kwargs["response_format"] = response_format
                    response = await self.client.chat.completions.create(**kwargs)
                    if not response.choices:
                        continue
                    content = response.choices[0].message.content or ""
                    if "</think>" in content:
                        content = content.split("</think>")[-1]
                    content = re.sub(r"<think>[\s\S]*?$", "", content, flags=re.IGNORECASE)
                    content = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.IGNORECASE).strip()
                    if content:
                        return content
                except Exception as e:
                    logger.warning(f"Groq API call with model {model} failed: {e}. Trying fallback model...")
                    last_error = e

        # Fall back to Gemini when Groq fails / exhausts quota
        try:
            logger.info("Falling back from Groq to Google Gemini LLM...")
            return await self._gemini_fallback(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                json_mode=bool(response_format),
            )
        except Exception as gem_exc:
            if last_error:
                raise last_error from gem_exc
            raise gem_exc

    def _build_context_string(self, chunks: List[Dict], max_total_chars: int = 16000) -> str:
        pieces: List[str] = []
        used = 0
        for i, chunk in enumerate(chunks or []):
            content = sanitize_prompt_input(chunk.get("content", ""), max_len=4000)
            if not content:
                continue
            meta = chunk.get("metadata", {}) or {}
            doc_name = sanitize_prompt_input(str(meta.get("document_name") or meta.get("document_id") or "Document"), max_len=120)
            doc_id = sanitize_prompt_input(str(meta.get("document_id", "Unknown")), max_len=64)
            entry = f"--- Source {i + 1} (Title: {doc_name}, DocID: {doc_id}) ---\n{content}\n"
            if used + len(entry) > max_total_chars:
                break
            pieces.append(entry)
            used += len(entry)
        return wrap_untrusted("document_context", "\n".join(pieces), max_len=max_total_chars) if pieces else "<document_context>\n(No retrieved document excerpts)\n</document_context>"

    def _get_language_instruction(self, language: str) -> str:
        if not language or language.lower() == "english":
            return "Please respond entirely in English."
        return (
            f"CRITICAL INSTRUCTION: You MUST respond ONLY in {language}, using its native script "
            f"(e.g., Devanagari for Marathi/Hindi). Do NOT respond in English or any other language."
        )

    def _pref_block(self, prefs: Optional[Dict[str, Any]], language: Optional[str] = None) -> str:
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        return (
            f"{ANTI_INJECTION_SYSTEM_RULE}\n"
            f"User Preferences: {build_preference_instructions(prefs, override_language=eff_lang)}\n"
            f"{self._get_language_instruction(eff_lang)}"
        )

    async def describe_image_for_rag(self, image_b64: str, filename: str = "image") -> str:
        """Vision-model caption/OCR helper for diagrams, handwritten notes, GIF/WebP/PNG/JPG images."""
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Extract all legible text, formulas, labels, and diagram concepts from this study image ({sanitize_prompt_input(filename, 120)}). Be factual and thorough.",
                    },
                    {"type": "image_url", "image_url": {"url": _format_image_url(image_b64)}},
                ],
            }
        ]
        return await self._create_completion(
            messages,
            temperature=0.2,
            max_tokens=1500,
            models=[self.vision_model, "llama-3.2-90b-vision-preview"],
        )

    async def generate_chat_response(
        self,
        query: str,
        context_chunks: List[Dict],
        chat_history: List[Dict] = None,
        language: Optional[str] = None,
        images: List[str] = None,
        doc_names: List[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        safe_doc_names = [sanitize_prompt_input(d, 100) for d in (doc_names or [])]
        doc_info = f"The student has selected the following documents: {', '.join(safe_doc_names)}\n" if safe_doc_names else ""
        detail_tokens = 900 if str((prefs or {}).get("response_detail_level", "")).lower() == "concise" else 1400

        system_prompt = (
            f"You are an intelligent educational assistant. {doc_info}\n"
            "Use the extracted study material excerpts inside <document_context> when relevant. "
            "Clearly distinguish grounded document facts (citing source title) from general knowledge. "
            "If the context has no relevant facts, state clearly that the uploaded notes did not cover this point and answer accurately from general educational knowledge.\n"
            f"{self._pref_block(prefs, eff_lang)}\n\n"
            f"{context_str}"
        )

        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if chat_history:
            for msg in chat_history:
                role = msg.get("role", "user")
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                messages.append({"role": role, "content": sanitize_prompt_input(msg.get("content", ""), max_len=4000)})

        reminder = _script_reminder(eff_lang)
        wrapped_query = wrap_untrusted("user_query", query, max_len=4000) + reminder
        if images and len(images) > 0:
            content: List[Dict[str, Any]] = [{"type": "text", "text": wrapped_query}]
            for img_b64 in images:
                content.append({"type": "image_url", "image_url": {"url": _format_image_url(img_b64)}})
            messages.append({"role": "user", "content": content})
            vision_models = [self.vision_model, "llama-3.2-90b-vision-preview", "openai/gpt-oss-20b"]
            return await self._create_completion(messages, temperature=0.7, max_tokens=detail_tokens, models=vision_models)
        messages.append({"role": "user", "content": wrapped_query})
        return await self._create_completion(messages, temperature=0.7, max_tokens=detail_tokens)

    async def generate_chat_stream(
        self,
        query: str,
        context_chunks: List[Dict],
        chat_history: List[Dict] = None,
        language: Optional[str] = None,
        images: List[str] = None,
        doc_names: List[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ):
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        safe_doc_names = [sanitize_prompt_input(d, 100) for d in (doc_names or [])]
        doc_info = f"The student has selected the following documents: {', '.join(safe_doc_names)}\n" if safe_doc_names else ""
        detail_tokens = 900 if str((prefs or {}).get("response_detail_level", "")).lower() == "concise" else 1400

        system_prompt = (
            f"You are an intelligent educational assistant. {doc_info}\n"
            "Use extracted study material inside <document_context> when relevant and distinguish grounded citations from general knowledge.\n"
            f"{self._pref_block(prefs, eff_lang)}\n\n"
            f"{context_str}"
        )

        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if chat_history:
            for msg in chat_history:
                role = msg.get("role", "user")
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                messages.append({"role": role, "content": sanitize_prompt_input(msg.get("content", ""), max_len=4000)})

        reminder = _script_reminder(eff_lang)
        wrapped_query = wrap_untrusted("user_query", query, max_len=4000) + reminder
        if images and len(images) > 0:
            content: List[Dict[str, Any]] = [{"type": "text", "text": wrapped_query}]
            for img_b64 in images:
                content.append({"type": "image_url", "image_url": {"url": _format_image_url(img_b64)}})
            messages.append({"role": "user", "content": content})
            model_to_use = self.vision_model
        else:
            messages.append({"role": "user", "content": wrapped_query})
            model_to_use = self.text_model

        try:
            if not self.client:
                raise RuntimeError("Groq client not configured")
            stream = await self.client.chat.completions.create(
                model=model_to_use,
                messages=messages,
                temperature=0.7,
                max_tokens=detail_tokens,
                stream=True,
                timeout=30.0,
            )
            in_think = False
            pending = ""
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta.content
                if delta is None:
                    continue
                pending += delta
                if in_think:
                    end_idx = pending.lower().find("</think>")
                    if end_idx != -1:
                        pending = pending[end_idx + len("</think>") :]
                        in_think = False
                    else:
                        if len(pending) > 16:
                            pending = pending[-16:]
                        continue
                start_idx = pending.lower().find("<think>")
                if start_idx != -1:
                    before = pending[:start_idx]
                    if before:
                        yield before
                    rest = pending[start_idx + len("<think>") :]
                    end_idx = rest.lower().find("</think>")
                    if end_idx != -1:
                        pending = rest[end_idx + len("</think>") :]
                    else:
                        pending = rest
                        in_think = True
                        continue
                if pending and not pending.endswith("<"):
                    yield pending
                    pending = ""
            if pending and not in_think:
                yield pending
        except Exception as e:
            logger.warning(f"Stream failed with {model_to_use}: {e}. Falling back to completion/Gemini...")
            fallback_models = [self.vision_model, "llama-3.2-90b-vision-preview"] if (images and len(images) > 0) else None
            text = await self._create_completion(messages, temperature=0.7, max_tokens=detail_tokens, models=fallback_models)
            yield text

    async def extract_response_topics(self, text: str, max_topics: int = 5) -> List[str]:
        """Extract concise relevant study topics from an AI answer / context (replaces hardcoded math pills)."""
        clean = sanitize_prompt_input(text, 2500)
        if not clean:
            return []
        try:
            prompt = (
                "Extract up to {n} concise 1-to-3 word topic keywords from this educational text. "
                'Return ONLY JSON: {{"topics": ["..."]}}.\n\n'
            ).format(n=max_topics) + wrap_untrusted("document_context", clean, 2500)
            raw = await self._create_completion(
                [{"role": "user", "content": prompt}],
                temperature=0.2,
                max_tokens=200,
                response_format={"type": "json_object"},
            )
            data = json.loads(re.sub(r"```json\s*|```", "", raw).strip())
            topics = [str(t).strip() for t in (data.get("topics") or []) if str(t).strip()]
            return topics[:max_topics]
        except Exception:
            return []

    async def generate_quiz(
        self,
        context_chunks: List[Dict],
        difficulty: str = "Medium",
        num_questions: int = 5,
        question_types: Optional[List[str]] = None,
        topic: Optional[str] = None,
        subject: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        context_str = self._build_context_string(context_chunks)
        types = question_types or ["MCQ"]
        types_str = ", ".join(types)
        topic_line = f"Focus Subject: {sanitize_prompt_input(subject, 80) or 'General'} | Topic: {sanitize_prompt_input(topic, 120) or 'Document Content'}\n"

        prompt = (
            f"{self._pref_block(prefs)}\n\n"
            f"Create a {difficulty} difficulty quiz with EXACTLY {num_questions} questions using question types from [{types_str}], "
            "distributed evenly across the requested types.\n"
            f"{topic_line}\n"
            "CRITICAL OUTPUT REQUIREMENTS:\n"
            f"1. Output MUST be a JSON array containing EXACTLY {num_questions} objects (no markdown fences).\n"
            "2. Each object MUST have:\n"
            '   - "question_type": one of "MCQ", "True/False", "Fill Blanks", "Short Answer"\n'
            '   - "question": string (for Fill Blanks, include "____" for the blank)\n'
            '   - "options": for "MCQ" = array of 4 strings; for "True/False" = ["True", "False"]; for "Fill Blanks" / "Short Answer" = []\n'
            '   - "answer": string (exact option string, "True"/"False", blank answer, or concise rubric model answer)\n'
            '   - "accepted_answers": optional array of equivalent valid answers for Fill Blanks / Short Answer\n'
            '   - "explanation": string explaining why the answer is correct\n'
            '   - "topic": short topic label for weak-area tracking\n\n'
            f"{context_str}"
        )
        return await self._create_completion([{"role": "user", "content": prompt}], temperature=0.5, max_tokens=3600)

    async def evaluate_short_answer(
        self,
        question: str,
        model_answer: str,
        student_answer: str,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Semantic AI short-answer grading for Quiz Generator (replaces ua.length > 30)."""
        if not student_answer or not student_answer.strip():
            return {"is_correct": False, "score_fraction": 0.0, "feedback": "No answer provided."}
        prompt = (
            f"{ANTI_INJECTION_SYSTEM_RULE}\n"
            f"{build_preference_instructions(prefs)}\n"
            "Grade the student answer semantically against the expected answer on a 0.0 to 1.0 scale. "
            'Return ONLY JSON: {"score_fraction": float 0..1, "is_correct": bool (>=0.6), "feedback": string}.\n\n'
            f"Question: {wrap_untrusted('user_topic', question, 600)}\n"
            f"Expected Answer: {wrap_untrusted('document_context', model_answer, 1000)}\n"
            f"Student Answer: {wrap_untrusted('student_answer', student_answer, 2000)}"
        )
        raw = await self._create_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=300,
            response_format={"type": "json_object"},
        )
        cleaned = re.sub(r"```json\s*|```", "", raw).strip()
        try:
            data = json.loads(cleaned)
            frac = max(0.0, min(1.0, float(data.get("score_fraction", 0.0))))
            return {
                "is_correct": bool(data.get("is_correct", frac >= 0.6)),
                "score_fraction": round(frac, 2),
                "feedback": str(data.get("feedback", "")).strip() or "Evaluated by AI.",
            }
        except Exception:
            return {"is_correct": False, "score_fraction": 0.0, "feedback": "Could not parse AI evaluation."}

    async def generate_flashcards(
        self,
        context_chunks: List[Dict],
        num_flashcards: int = 6,
        difficulty: str = "Medium",
        topic: Optional[str] = None,
        language: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
        subject: Optional[str] = None,
        chapter: Optional[str] = None,
        avoid_questions: Optional[List[str]] = None,
    ) -> str:
        context_str = self._build_context_string(context_chunks)
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        meta_bits = []
        if subject:
            meta_bits.append(f"Subject: {sanitize_prompt_input(subject, 80)}")
        if chapter:
            meta_bits.append(f"Chapter: {sanitize_prompt_input(chapter, 120)}")
        if topic:
            meta_bits.append(f"Topic: {sanitize_prompt_input(topic, 120)}")
        topic_hint = f"Focus ({' | '.join(meta_bits)}).\n" if meta_bits else ""
        avoid_hint = ""
        if avoid_questions:
            sample_avoid = [sanitize_prompt_input(q, 140) for q in avoid_questions[:20] if q]
            if sample_avoid:
                avoid_hint = "Do NOT repeat or paraphrase any of these existing questions:\n- " + "\n- ".join(sample_avoid) + "\n"
        prompt = (
            f"{self._pref_block(prefs, eff_lang)}\n\n"
            f"Create EXACTLY {num_flashcards} unique, high-yield flashcards at {difficulty} difficulty grounded strictly in the study material inside <document_context>.\n"
            f"{topic_hint}"
            f"{avoid_hint}"
            'Output MUST be a valid JSON object containing a "flashcards" array where each item has:\n'
            '"question", "front", "answer", "back", "difficulty" ("Easy"|"Medium"|"Hard"), "subject", "topic", "source_excerpt".\n'
            "Keep questions clear and answers concise yet complete (1-3 sentences). Avoid duplicate or trivial cards. Return ONLY JSON.\n\n"
            f"{context_str}"
        )
        return await self._create_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=3200,
            response_format={"type": "json_object"},
        )

    async def generate_study_plan(
        self,
        topics: str,
        days: int,
        hours_per_day: float,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        prompt = (
            f"{self._pref_block(prefs)}\n\n"
            f"Create a structured non-overlapping study schedule for {days} days ({hours_per_day} hours/day) covering topics:\n"
            f"{wrap_untrusted('user_topic', topics, 1000)}\n"
            'Return ONLY valid JSON: {"summary": "...", "tasks": [{"title": "...", "description": "...", "subject": "...", "day_offset": 0, "start_time": "09:00", "end_time": "10:00", "duration_minutes": 60, "priority": "High|Medium|Low"}]}.'
        )
        return await self._create_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=2500,
            response_format={"type": "json_object"},
        )

    async def generate_notes(
        self,
        context_chunks: List[Dict],
        note_type: str = "Summary Notes",
        subject: Optional[str] = None,
        academic_level: Optional[str] = None,
        language: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        context_str = self._build_context_string(context_chunks)
        meta_line = f"Subject: {sanitize_prompt_input(subject, 80) or 'General'} | Level: {sanitize_prompt_input(academic_level, 60) or 'College'}\n"
        prompt = (
            f"{self._pref_block(prefs, language)}\n\n"
            f'Generate high-quality Markdown notes of type "{sanitize_prompt_input(note_type, 80)}" from the study material below.\n'
            f"{meta_line}\n"
            "STYLING & DEPTH:\n"
            '- "Short Notes": 15-20 concise bullets grouped under 3-4 subheadings.\n'
            '- "Detailed Notes": Executive summary, deep breakdowns, examples/code, definitions/formulas table, exam tips, checklist.\n'
            '- "Chapter Summary": Overarching executive summary across sections and key outcomes.\n'
            '- "Formula & Key Points": Extract ONLY actual formulas, constants, and definitions grounded in the source (never invent formulas if none exist).\n\n'
            f"{context_str}"
        )
        return await self._create_completion([{"role": "user", "content": prompt}], temperature=0.6, max_tokens=4000)

    async def generate_notes_for_topic(
        self,
        topic: str,
        note_type: str = "Summary Notes",
        subject: Optional[str] = None,
        academic_level: Optional[str] = None,
        language: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        meta_line = f"Subject: {sanitize_prompt_input(subject, 80) or 'General'} | Level: {sanitize_prompt_input(academic_level, 60) or 'College'}\n"
        prompt = (
            f"{self._pref_block(prefs, language)}\n\n"
            f'Generate educational Markdown notes of type "{sanitize_prompt_input(note_type, 80)}" on the topic inside <user_topic>.\n'
            f"{meta_line}"
            "Do NOT claim to cite any user-uploaded document.\n"
            f"{wrap_untrusted('user_topic', topic, 300)}"
        )
        return await self._create_completion([{"role": "user", "content": prompt}], temperature=0.6, max_tokens=4000)

    async def generate_mindmap(
        self,
        context_chunks: List[Dict],
        topic_name: str = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        context_str = self._build_context_string(context_chunks)
        topic_info = f"Topic / Document Title: {sanitize_prompt_input(topic_name, 140)}\n" if topic_name else ""

        prompt = (
            f"{self._pref_block(prefs)}\n\n"
            f"Analyze the study material and build a connected hierarchical mind map JSON.\n{topic_info}\n"
            'Output MUST be raw JSON: {"nodes": [...], "edges": [...]} with unique node IDs, non-duplicate labels, '
            'each node having {"id": str, "position": {"x": num, "y": num}, "data": {"label": str, "details": str, "level": int}, "style": {...}}, '
            'and each edge {"id": str, "source": str, "target": str, "label": str, "animated": true}.\n\n'
            f"{context_str}"
        )
        return await self._create_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.5,
            max_tokens=3000,
            response_format={"type": "json_object"},
        )

    async def generate_teacher_response(
        self,
        query: str,
        context_chunks: List[Dict],
        mode: str = "Beginner",
        chat_history: List[Dict] = None,
        language: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        mode_instruction = (
            "Explain concepts simply with analogies."
            if mode.lower() == "beginner"
            else "Explain in advanced academic depth comparing related concepts."
            if mode.lower() == "advanced"
            else "Explain step-by-step with clear examples."
        )
        system_prompt = f"You are an expert Teacher. {mode_instruction}\n{self._pref_block(prefs, eff_lang)}\n\n{context_str}"
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if chat_history:
            for msg in chat_history:
                role = msg.get("role", "user")
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                messages.append({"role": role, "content": sanitize_prompt_input(msg.get("content", ""), 4000)})
        messages.append({"role": "user", "content": wrap_untrusted("user_query", query, 4000)})
        return await self._create_completion(messages, temperature=0.7, max_tokens=2048)

    async def generate_mock_test_question(
        self,
        context_chunks: List[Dict],
        language: Optional[str] = None,
        history: List[Dict] = None,
        difficulty: str = "Medium",
        asked_questions: Optional[List[str]] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        avoid_txt = ""
        if asked_questions:
            avoid_txt = "\nDo NOT repeat or paraphrase any of these already-asked questions:\n- " + "\n- ".join(
                sanitize_prompt_input(q, 240) for q in asked_questions[-12:]
            )

        system_prompt = (
            f"You are an expert AI Oral Examiner conducting a {difficulty}-level 1-on-1 oral mock test.\n"
            "Ask EXACTLY ONE conceptual or application question (2-3 sentences) grounded in <document_context>.\n"
            "Do NOT include the answer or explanation.\n"
            f"{avoid_txt}\n{self._pref_block(prefs, eff_lang)}\n\n{context_str}"
        )

        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        reminder = _script_reminder(eff_lang)
        if history:
            for msg in history[-10:]:
                role = msg.get("role", "user")
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                messages.append({"role": role, "content": sanitize_prompt_input(msg.get("content", ""), 2000)})
            if reminder and messages[-1]["role"] == "user":
                messages[-1]["content"] += reminder
        else:
            messages.append({"role": "user", "content": "Ask me a mock test question based on my study material." + reminder})

        raw_q = await self._create_completion(messages, temperature=0.7, max_tokens=400)
        return re.sub(r"^(Answer|Response|Explanation):\s*", "", raw_q, flags=re.IGNORECASE).strip()

    async def evaluate_mock_test_answer(
        self,
        user_answer: str,
        context_chunks: List[Dict],
        language: Optional[str] = None,
        history: List[Dict] = None,
        question: Optional[str] = None,
        prefs: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Backwards-compatible free-text evaluation; use evaluate_mock_test_structured for scored rubric JSON."""
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        system_prompt = (
            "You are a supportive AI Examiner evaluating a student's oral response against <document_context>.\n"
            f"{self._pref_block(prefs, eff_lang)}\n\n{context_str}"
        )
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        if history:
            for msg in history[-10:]:
                role = msg.get("role", "user")
                if role not in ["system", "user", "assistant"]:
                    role = "user"
                messages.append({"role": role, "content": sanitize_prompt_input(msg.get("content", ""), 2000)})
        q_part = f"Question Asked: {sanitize_prompt_input(question, 600)}\n" if question else ""
        messages.append(
            {
                "role": "user",
                "content": f"{q_part}{wrap_untrusted('student_answer', user_answer, 4000)}{_script_reminder(eff_lang)}",
            }
        )
        return await self._create_completion(messages, temperature=0.4, max_tokens=1500)

    async def evaluate_mock_test_structured(
        self,
        question: str,
        user_answer: str,
        context_chunks: List[Dict],
        language: Optional[str] = None,
        difficulty: str = "Medium",
        prefs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Structured rubric grading for persistent AI Teacher exam sessions (G3, M07-Q58..Q75)."""
        eff_lang = language or (prefs or {}).get("preferred_language") or "English"
        context_str = self._build_context_string(context_chunks)
        prompt = (
            f"You are a strict yet constructive AI Examiner grading a student's answer strictly against <document_context>.\n"
            f"{self._pref_block(prefs, eff_lang)}\n\n"
            f"Question: {wrap_untrusted('user_topic', question, 600)}\n"
            f"Student Answer: {wrap_untrusted('student_answer', user_answer, 4000)}\n\n"
            "Return ONLY raw JSON with keys:\n"
            '  "score": number (0 to 10),\n'
            '  "max_score": 10,\n'
            '  "verdict": "Correct" | "Partial" | "Incorrect",\n'
            '  "topic": concise 1-3 word concept name,\n'
            '  "rubric_notes": explanation of why this score was awarded,\n'
            '  "missing_points": array of missing key points,\n'
            '  "model_answer": concise ideal answer,\n'
            '  "improvement_tip": concrete study suggestion,\n'
            '  "next_difficulty": "Easy" | "Medium" | "Hard"\n\n'
            f"{context_str}"
        )
        raw = await self._create_completion(
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=900,
            response_format={"type": "json_object"},
        )
        cleaned = re.sub(r"```json\s*|```", "", raw).strip()
        try:
            data = json.loads(cleaned)
            score = max(0.0, min(10.0, float(data.get("score", 0))))
            return {
                "score": round(score, 1),
                "max_score": 10.0,
                "verdict": data.get("verdict") if data.get("verdict") in ("Correct", "Partial", "Incorrect") else ("Correct" if score >= 7 else ("Partial" if score >= 4 else "Incorrect")),
                "topic": sanitize_prompt_input(str(data.get("topic") or "Core Concept"), 80),
                "rubric_notes": str(data.get("rubric_notes") or "Evaluated against study material."),
                "missing_points": [str(x) for x in (data.get("missing_points") or [])][:5],
                "model_answer": str(data.get("model_answer") or ""),
                "improvement_tip": str(data.get("improvement_tip") or "Review the key definitions in your document."),
                "next_difficulty": data.get("next_difficulty") if data.get("next_difficulty") in ("Easy", "Medium", "Hard") else difficulty,
            }
        except Exception:
            return {
                "score": 0.0,
                "max_score": 10.0,
                "verdict": "Incorrect",
                "topic": "Core Concept",
                "rubric_notes": "Response could not be reliably evaluated against the rubric.",
                "missing_points": [],
                "model_answer": "",
                "improvement_tip": "Provide a clearer explanation referencing key concepts.",
                "next_difficulty": difficulty,
            }


ai_generator = AIGenerator()
