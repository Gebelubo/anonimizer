#!/bin/bash
# Removes the Anonymizer (program, its own Python environment, Portuguese model, shortcuts).
pkill -f "Anonimizador/app.py" 2>/dev/null
rm -rf "$HOME/Library/Application Support/Anonimizador"
rm -rf "$HOME/Applications/Anonimizador.app"
rm -f "$HOME/Desktop/Anonimizador"
printf "\n  Anonimizador removido.\n\n"
