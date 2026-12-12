"""Vercel WSGI entry point; frontend and API share one origin."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app import create_app
app = create_app()
