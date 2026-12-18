#!/bin/bash
# Removes the Anonymizer (program, its own Python environment, Portuguese model, shortcuts).
# The system Python and conda are not touched.
pkill -f "anonimizador/app.py" 2>/dev/null
rm -rf "$HOME/.local/share/anonimizador"
rm -f "$HOME/.local/share/applications/anonimizador.desktop"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
rm -f "$DESK/anonimizador.desktop"
printf "\n  Anonimizador removido.\n\n"
