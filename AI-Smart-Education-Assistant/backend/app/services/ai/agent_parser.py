import json
import logging
import re
from typing import Dict, Any
from groq import AsyncGroq
from app.core.config import settings

logger = logging.getLogger(__name__)

_VALID_INTENTS = {
    "CHAT",
    "GENERATE_NOTES",
    "GENERATE_MINDMAP",
    "AI_TEACHER_TEST",
    "GENERATE_QUIZ",
    "GENERATE_FLASHCARDS",
    "UNKNOWN",
}

def _extract_first_json_object(text: str) -> str:
    start = text.find("{")
    if start == -1:
        return text
    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if escape:
            escape = False
            continue
        if ch == "\\" and in_string:
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1]
    return text

class SympraAgentParser:
    def __init__(self):
        self.client = AsyncGroq(api_key=settings.GROQ_API_KEY, timeout=20.0)
        self.models_to_try = [
            "openai/gpt-oss-20b",
            "llama-3.3-70b-versatile",
            "groq/compound",
            "qwen/qwen3.6-27b",
            "groq/compound-mini"
        ]
        self._json_mode_models = {"openai/gpt-oss-20b", "llama-3.3-70b-versatile"}

    async def parse_intent(self, transcript: str, current_page: str) -> Dict[str, Any]:
        system_prompt = """
        You are the 'Sympra Voice Agent Brain'. 
        The user has spoken a command.
        You must analyze the command and extract the intent and target parameters.
        
        Supported Intents:
        - CHAT: User wants to ask a question to the AI chat.
        - GENERATE_NOTES: User wants to generate notes from a document or topic.
        - GENERATE_MINDMAP: User wants to generate a mind map (e.g., "mind map", "mindmap").
        - AI_TEACHER_TEST: User wants to start a test/quiz with the AI Teacher.
        - GENERATE_QUIZ: User wants to generate a quiz.
        - GENERATE_FLASHCARDS: User wants to generate flashcards.
        - UNKNOWN: The intent is not recognized.

        Language Instructions:
        - YOU MUST ALWAYS set "detected_language" to "en" and your "speech_reply" MUST be in pure English language, regardless of what language the user speaks.
        - The user will often speak in Marathi or Hindi mixed with English (e.g. "mala quiz generate kar", "flashcards banav", "mind map dakhava", "mala test ghya").
        - Map these precisely! If they say "quiz" -> GENERATE_QUIZ. If they say "flashcards" -> GENERATE_FLASHCARDS. If they say "notes" -> GENERATE_NOTES. If they say "test" or "test ghya" -> AI_TEACHER_TEST.
        - Pay close attention to their NEWEST command. Do not stick to old tasks if they ask for a new feature.

        You MUST output your response STRICTLY as a JSON object matching this schema:
        {
            "detected_language": "en",
            "intent": "CHAT" | "GENERATE_NOTES" | "GENERATE_MINDMAP" | "AI_TEACHER_TEST" | "GENERATE_QUIZ" | "GENERATE_FLASHCARDS" | "UNKNOWN",
            "parameters": {
                "source": "document" | "selected_document" | "topic" | null,
                "topic_name": "string or null",
                "chat_query": "string or null"
            },
            "speech_reply": "A brief, natural reply in English confirming the action."
        }
        
        Do NOT wrap the JSON in markdown blocks like ```json. Output ONLY the raw JSON object.
        """
        
        prompt = f"Current Page: {current_page}\nUser Transcript: \"{transcript}\""
        
        last_error = None
        for model in self.models_to_try:
            result_text = ""
            try:
                logger.info(f"Parsing intent with model {model} for transcript: '{transcript}'")
                kwargs: Dict[str, Any] = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": 0.1,
                    "timeout": 20.0,
                }
                if model in self._json_mode_models:
                    kwargs["response_format"] = {"type": "json_object"}
                response = await self.client.chat.completions.create(**kwargs)
                if not response.choices:
                    continue
                
                result_text = response.choices[0].message.content or ""
                if "</think>" in result_text:
                    result_text = result_text.split("</think>")[-1]
                result_text = re.sub(r'<think>[\s\S]*?$', '', result_text, flags=re.IGNORECASE)
                result_text = re.sub(r'<think>[\s\S]*?</think>', '', result_text, flags=re.IGNORECASE).strip()

                result_text = _extract_first_json_object(result_text)
                parsed = json.loads(result_text)
                if not isinstance(parsed, dict):
                    raise ValueError("Parsed intent payload is not a JSON object")
                intent = parsed.get("intent", "UNKNOWN")
                if intent not in _VALID_INTENTS:
                    intent = "UNKNOWN"
                params = parsed.get("parameters")
                if not isinstance(params, dict):
                    params = {}
                return {
                    "detected_language": str(parsed.get("detected_language") or "en"),
                    "intent": intent,
                    "parameters": params,
                    "speech_reply": str(parsed.get("speech_reply") or "Processing your request."),
                }
            except (json.JSONDecodeError, ValueError) as e:
                logger.error(f"JSON Parsing Error with model {model}: {e} - Raw output: {result_text}")
                last_error = e
            except Exception as e:
                logger.warning(f"Groq API call for model {model} failed: {e}. Trying fallback model...")
                last_error = e

        logger.error(f"All models failed parsing intent: {last_error}")
        return {
            "detected_language": "en",
            "intent": "UNKNOWN",
            "parameters": {},
            "speech_reply": "I'm sorry, I couldn't understand that."
        }

agent_parser = SympraAgentParser()


