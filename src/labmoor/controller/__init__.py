"""Opt-in controller for durable, local CPU studies. Never starts on import."""

API = "controller/1"
PREVIOUS = 8001
REPORT_SCHEMA = 8002
SCHEDULE_SCHEMA = 8003
SCHEMA = 8004
READABLE = (PREVIOUS, REPORT_SCHEMA, SCHEDULE_SCHEMA, SCHEMA)
TARGET = "local-cpu"
