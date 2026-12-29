"""A tiny Groq client (Groq speaks the same language as OpenAI's chat API).
No extra package is needed. Everything here fails SOFT: the callers catch GroqUnavailable and
the app simply works without the AI model.

Tests replace post_json() so they never touch the internet.
"""
import base64
import io
import json
import re
import time
import urllib.error
import urllib.request

from django.conf import settings
from PIL import Image

URL = 'https://api.groq.com/openai/v1/chat/completions'
MAX_IMAGES = 5            # Groq accepts at most 5 images in one request
IMAGE_MAX_SIDE = 1280     # photos are shrunk to this before sending (small and fast)


class GroqUnavailable(Exception):
    def __init__(self, message, status=None, retry_after=None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after

    @property
    def friendly(self):
        """A short sentence a person can act on."""
        status, text = self.status, str(self).lower()
        if status == 429:
            return 'Groq says too many requests were sent (free plan limit). Wait a minute and reload the page.'
        if status in (401, 403):
            return 'Groq did not accept the API key. Check GROQ_API_KEY in your private .env file.'
        if status in (400, 404):
            return 'Groq did not accept the request or the model name (%s). Check GROQ_MODEL.' % settings.GROQ_MODEL
        if status is not None and status >= 500:
            return 'Groq is having problems right now. Try again later.'
        if 'reach' in text:
            return 'Could not reach Groq. Check the internet connection or a firewall.'
        return 'The AI answer could not be used.'


def is_enabled():
    return bool(getattr(settings, 'GROQ_ENABLED', False) and getattr(settings, 'GROQ_API_KEY', ''))


def post_json(payload):
    """One call to Groq. Returns the decoded answer or raises GroqUnavailable."""
    request = urllib.request.Request(
        URL, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + settings.GROQ_API_KEY,
                 'User-Agent': 'VerilabelAI/1.0'})
    try:
        with urllib.request.urlopen(request, timeout=settings.GROQ_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        body = error.read().decode('utf-8', 'replace')[:400]
        try:
            retry_after = float(error.headers.get('retry-after'))
        except (TypeError, ValueError, AttributeError):
            retry_after = None
        raise GroqUnavailable('Groq answered HTTP %s: %s' % (error.code, body), status=error.code,
                              retry_after=retry_after)
    except Exception as error:
        raise GroqUnavailable('Could not reach Groq: %s' % error)


def parse_json(text):
    """The first JSON object inside the model's answer (it may add words or code fences around it)."""
    text = re.sub(r'<think>.*?</think>', '', text or '', flags=re.S)
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end <= start:
        raise GroqUnavailable('The AI answer did not contain JSON.')
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        raise GroqUnavailable('The AI answer was not valid JSON.')


def send(payload):
    """One call; if Groq says "too many requests" (or is busy) wait a few seconds and try once more."""
    try:
        return post_json(payload)
    except GroqUnavailable as error:
        if error.status in (429, 503):
            time.sleep(min(error.retry_after or 3, 8))
            return post_json(payload)
        raise


def chat_json(messages, max_tokens=1200):
    """Ask the model and get a Python dict back."""
    payload = {
        'model': settings.GROQ_MODEL,
        'messages': messages,
        'temperature': 0.2,
        'max_tokens': max_tokens,
        'response_format': {'type': 'json_object'},
    }
    if settings.GROQ_MODEL.startswith('qwen/qwen3.8'):
        # Instruct mode (no long "thinking"): faster, and the answer is only the JSON.
        payload['reasoning_effort'] = 'none'
        payload['reasoning_format'] = 'hidden'
    try:
        data = send(payload)
    except GroqUnavailable as error:
        # A model that does not know the reasoning options: try again without them.
        if error.status == 400 and 'reasoning' in str(error).lower() and 'reasoning_effort' in payload:
            payload.pop('reasoning_effort')
            payload.pop('reasoning_format', None)
            data = send(payload)
        else:
            raise
    try:
        content = data['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        raise GroqUnavailable('Groq sent an answer in an unexpected shape.')
    return parse_json(content)


def image_parts(paths):
    """The photos as base64 data URLs, shrunk to IMAGE_MAX_SIDE (unreadable files are skipped)."""
    parts = []
    for path in paths[:MAX_IMAGES]:
        try:
            with Image.open(path) as picture:
                picture = picture.convert('RGB')
                picture.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
                buffer = io.BytesIO()
                picture.save(buffer, 'JPEG', quality=85)
            encoded = base64.b64encode(buffer.getvalue()).decode('ascii')
            parts.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + encoded}})
        except Exception:
            continue
    return parts
