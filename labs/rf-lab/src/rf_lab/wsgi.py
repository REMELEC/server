"""WSGI entry point; configure RF_LAB_DATABASE before importing."""

from .api import create_app

app = create_app()
