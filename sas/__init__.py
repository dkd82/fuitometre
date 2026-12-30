"""Sas : passerelle de pseudonymisation réversible pour LLM.

Le Sas masque les données personnelles avant l'envoi à un modèle compatible avec
l'API OpenAI, puis restaure les valeurs d'origine dans la réponse. Il sert de
moteur et de cas d'usage historique à Fuitomètre.
"""

__version__ = "0.2.0"
