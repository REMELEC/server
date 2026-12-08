"""Gunicorn entry point of remelec-lab."""
from remelec_lab import create_app

app = create_app()
