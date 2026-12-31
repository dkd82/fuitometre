"""Sas: reversible pseudonymization gateway for LLMs.

Sas masks personal data before sending it to a model compatible with the
OpenAI API, then restores the original values in the response. It serves as
the engine and historical use case of Fuitomètre.
"""

__version__ = "0.2.1"
