import os
import sys

from django.apps import AppConfig
from django.conf import settings


class ConsultationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'consultations'

    def ready(self):
        if not getattr(settings, 'BILLING_WORKER_ENABLED', True):
            return
        # Only for the dev server. runserver's autoreloader runs the app twice:
        # start the thread only in the child that serves requests.
        if 'runserver' not in sys.argv:
            return
        if '--noreload' not in sys.argv and os.environ.get('RUN_MAIN') != 'true':
            return
        from .worker import start_worker
        start_worker(getattr(settings, 'BILLING_WORKER_INTERVAL', 5))
