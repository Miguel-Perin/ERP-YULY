"""Application entry point for one server with persistent SQLite storage."""
from app import app, init, seed_demo

init()
seed_demo()
