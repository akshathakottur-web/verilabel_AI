"""Tests every online part of Verilabel AI and says exactly what works and what does not.

    python manage.py check_online
"""
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from pipeline import groq_client
from reports import ai_suggestions, off_client


def ascii_only(text):
    return str(text).encode('ascii', 'replace').decode('ascii')


class Command(BaseCommand):
    help = 'Tests Groq and Open Food Facts from this computer and explains any problem.'

    def line(self, ok, text):
        self.stdout.write(('  OK      ' if ok else '  FAILED  ') + ascii_only(text))

    def handle(self, *args, **options):
        self.stdout.write('Groq')
        key = getattr(settings, 'GROQ_API_KEY', '')
        self.stdout.write('  key: %s | model: %s | enabled: %s | photos sent: %s' % (
            ('set (%d characters)' % len(key)) if key else 'MISSING', settings.GROQ_MODEL,
            settings.GROQ_ENABLED, settings.GROQ_SEND_IMAGES))
        if not groq_client.is_enabled():
            self.line(False, 'Groq is off. Put GROQ_API_KEY=... in your private .env file and restart the server.')
        else:
            started = time.time()
            try:
                answer = groq_client.chat_json([{'role': 'user', 'content': 'Reply with this JSON: {"ok": true}'}], max_tokens=50)
                self.line(True, 'simple question answered in %.1f s: %s' % (time.time() - started, answer))
            except groq_client.GroqUnavailable as error:
                self.line(False, error.friendly)
                self.stdout.write('            technical detail: ' + ascii_only(str(error)[:300]))
            started = time.time()
            try:
                messages = ai_suggestions.build_messages('Knorr Sweet Corn Chicken Soup', 'Knorr', 'Soups',
                                                         'energy_kcal 332, sodium_mg 4933', 'E')
                items = ai_suggestions.clean(groq_client.chat_json(messages, max_tokens=1400), 'Knorr Sweet Corn Chicken Soup')
                self.line(bool(items), '%d same-type soup suggestions in %.1f s: %s' % (
                    len(items), time.time() - started, ', '.join(i['name'] for i in items) or '(none)'))
            except groq_client.GroqUnavailable as error:
                self.line(False, error.friendly)
                self.stdout.write('            technical detail: ' + ascii_only(str(error)[:300]))

        self.stdout.write('Open Food Facts (free food database, needs internet)')
        checks = [
            ('product lookup by barcode', lambda: off_client.lookup_barcode('8901030824746')),
            ('Indian soups with a good grade', lambda: off_client.search_category('en:soups', 'a')),
            ('search by product name', lambda: off_client.search_name('Knorr soup')),
        ]
        for label, call in checks:
            started = time.time()
            try:
                result = call()
                size = len(result) if isinstance(result, list) else (1 if result else 0)
                self.line(True, '%s: %d result(s) in %.1f s' % (label, size, time.time() - started))
            except off_client.OffUnavailable as error:
                self.line(False, '%s: %s' % (label, error))
        self.stdout.write('')
        self.stdout.write('If Open Food Facts fails but Groq works, the cause is the network (a college or office '
                          'firewall can block it) or Open Food Facts being busy. The app still works without it.')
