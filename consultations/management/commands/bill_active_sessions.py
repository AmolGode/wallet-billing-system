import time

from django.core.management.base import BaseCommand

from consultations.worker import bill_active_sessions


class Command(BaseCommand):
    help = 'Bill all in_progress sessions once, or keep looping with --loop SECONDS.'

    def add_arguments(self, parser):
        parser.add_argument('--loop', type=int, default=0, help='Repeat every N seconds')

    def handle(self, *args, **opts):
        while True:
            n = bill_active_sessions()
            self.stdout.write(f'Processed {n} active session(s)')
            if not opts['loop']:
                break
            time.sleep(opts['loop'])
