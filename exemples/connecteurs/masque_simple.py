"""Example connector: a deliberately naive masking tool, for tests and documentation.

It reads a text on the standard input and writes the masked text on the standard
output, masking only e-mail addresses. Use it with:

    fuitometre rapport --espace ./espace --connecteur "cmd:python exemples/connecteurs/masque_simple.py"

A real connector wraps your own masking tool the same way.
"""
import re
import sys

texte = sys.stdin.buffer.read().decode("utf-8")
sys.stdout.buffer.write(re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[EMAIL]", texte).encode("utf-8"))
