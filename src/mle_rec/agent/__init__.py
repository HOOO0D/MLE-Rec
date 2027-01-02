"""Researcher and public provider interfaces."""
import os
import urllib.request

from ..llm import settings
from .compatible import NoRedirect, OpenAICompatible
from .interface import Provider, ProviderUnavailable
from .offline import MockProvider, OfflineReplies
from .researcher import ResearchAgent, summary
