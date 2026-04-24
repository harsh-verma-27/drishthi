import os
import time
from google import genai
from google.genai import types

gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

_GEMINI_MODEL = 'gemini-2.5-flash-lite'
_MAX_RETRIES = 2
_RETRY_DELAY_S = 3

# Maintains error state for client feedback.
_last_error: list = [None]


def analyze_region_with_gemini(prompt_payload):
    """Request SitRep generation from Gemini API with retry logic."""
    _last_error[0] = None
    last_exc = None
    for attempt in range(_MAX_RETRIES + 1):
        try:
            response = gemini_client.models.generate_content(
                model=_GEMINI_MODEL,
                contents=prompt_payload,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    http_options=types.HttpOptions(timeout=60000),  # 60 s in ms
                ),
            )
            return response.text
        except Exception as e:
            last_exc = e
            err_str = str(e)
            is_503 = '503' in err_str or 'UNAVAILABLE' in err_str
            print(f"Gemini AI Error (attempt {attempt + 1}): {e}")
            if is_503 and attempt < _MAX_RETRIES:
                time.sleep(_RETRY_DELAY_S)
                continue
            break
    _last_error[0] = str(last_exc)
    return None


def get_last_gemini_error():
    """Return the last Gemini error string, or None if the last call succeeded."""
    return _last_error[0]

def generate_survey_from_objective(objective):
    # Placeholder for generative survey formulation.
    pass