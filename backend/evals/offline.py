"""For evaluations whose provider is a stand-in: nothing is billed, so
nothing is counted against the AI spending limit and no database is
needed. Never use it around a real request."""

from unittest import mock

from app.integrations import ai_budget


def nothing_billed():
    return mock.patch.multiple(ai_budget, reserve=lambda *args: 0, settle=lambda *args: None)
