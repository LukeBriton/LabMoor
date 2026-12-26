"""Opt-in controller for durable, local CPU studies. Never starts on import."""

API = "controller/1"
PREVIOUS = 8001
REPORT_SCHEMA = 8002
SCHEMA = 8003
READABLE = (PREVIOUS, REPORT_SCHEMA, SCHEMA)
TARGET = "local-cpu"
