#!/bin/bash
# Anonymizer installer for Linux.
# Installs into ~/.local/share/anonimizador and creates shortcuts in the menu and on the desktop.

cd "$(dirname "$0")"
SRC="$(pwd)/app"
DEST="$HOME/.local/share/anonimizador"

step() { printf "\n  \033[36m[%s/5] %s\033[0m\n" "$1" "$2"; }
fail() { printf "\n  \033[31mNão foi possível concluir a instalação.\n  %s\033[0m\n\n" "$1"; read -r -p "  Pressione Enter para fechar " _; exit 1; }

printf "\n  \033[1mAnonimizador — instalação\033[0m\n"
printf "  Isso leva alguns minutos e só precisa ser feito uma vez.\n"

step 1 "Verificando o Python"
# Order: first the Python active in your terminal (conda, pyenv, ...), then the system ones.
version_ok() { "$1" -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,15) else 1)' >/dev/null 2>&1; }
can_venv()   { "$1" -c 'import venv, ensurepip' >/dev/null 2>&1; }
has_pip()    { "$1" -m pip --version >/dev/null 2>&1; }

CANDIDATES=()
for c in python python3 ${CONDA_PREFIX:+"$CONDA_PREFIX/bin/python"} \
         python3.12 python3.13 python3.11 python3.14 \
         "$HOME/miniconda3/bin/python" "$HOME/anaconda3/bin/python" "$HOME/miniforge3/bin/python"; do
  p="$(command -v "$c" 2>/dev/null)" || continue
  real="$(readlink -f "$p")"
  case " ${SEEN[*]} " in *" $real "*) continue ;; esac
  SEEN+=("$real"); CANDIDATES+=("$p")
done

PY=""; MODE=""; NO_VENV=""
for p in "${CANDIDATES[@]}"; do
  version_ok "$p" || continue
  if can_venv "$p"; then PY="$p"; MODE="venv"; break; fi
  [ -z "$NO_VENV" ] && NO_VENV="$p"
done
# Plan B: a Python without the venv module but with pip can still build the environment.
if [ -z "$PY" ]; then
  for p in "${CANDIDATES[@]}"; do
    if version_ok "$p" && has_pip "$p"; then PY="$p"; MODE="pip"; break; fi
  done
fi
if [ -z "$PY" ]; then
  if [ -n "$NO_VENV" ]; then
    v="$("$NO_VENV" -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')"
    fail "Seu Python ($NO_VENV) precisa de um complemento. Rode: sudo apt install python$v-venv"
  fi
  fail "Instale o Python 3.11 ou mais novo (ex.: sudo apt install python3 python3-venv) e rode de novo."
fi
echo "      Usando $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"

step 2 "Copiando os arquivos do programa"
pkill -f "anonimizador/app.py" 2>/dev/null; pkill -f "Anonimizador/app.py" 2>/dev/null; sleep 1  # close a running copy
mkdir -p "$DEST"
# remove files of older versions, keep only the Python environment (.venv)
find "$DEST" -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} +
cp -R "$SRC/." "$DEST/" || fail "Não consegui copiar os arquivos."

step 3 "Instalando os componentes (pode demorar alguns minutos)"
VENV="$DEST/.venv"
venv_ok() {
  [ -f "$VENV/pyvenv.cfg" ] && [ -x "$VENV/bin/python" ] &&
  "$VENV/bin/python" -c 'import sys; sys.exit(0 if sys.prefix != sys.base_prefix else 1)' 2>/dev/null &&
  "$VENV/bin/python" -m pip --version >/dev/null 2>&1
}
if ! venv_ok; then
  rm -rf "$VENV"   # remove leftovers of a failed previous attempt
  if [ "$MODE" = "venv" ]; then
    "$PY" -m venv "$VENV"
  else
    "$PY" -m venv --without-pip "$VENV" && "$PY" -m pip --python "$VENV/bin/python" install --quiet pip
  fi
  venv_ok || fail "Não consegui criar o ambiente do programa com $PY."
fi
VPY="$DEST/.venv/bin/python"
"$VPY" -m pip install --upgrade pip --quiet --disable-pip-version-check
"$VPY" -m pip install -r "$DEST/requirements.txt" --quiet --disable-pip-version-check \
  || fail "Falha ao instalar os componentes. Verifique a internet e tente de novo."

step 4 "Baixando o modelo de português (cerca de 550 MB, só desta vez)"
"$VPY" -c "import spacy.util, sys; sys.exit(0 if spacy.util.is_package('pt_core_news_lg') else 1)" 2>/dev/null \
  || "$VPY" -m spacy download pt_core_news_lg \
  || fail "Falha ao baixar o modelo. Verifique a internet e tente de novo."

step 5 "Criando os atalhos"
DESKTOP_FILE="$HOME/.local/share/applications/anonimizador.desktop"
mkdir -p "$(dirname "$DESKTOP_FILE")"
cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Anonimizador
Comment=Remove dados pessoais de textos, sem internet
Exec="$VPY" "$DEST/app.py"
Path=$DEST
Icon=$DEST/icons/anonymizer.png
Terminal=false
Categories=Utility;Office;
EOF
chmod +x "$DESKTOP_FILE"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESK" ]; then
  cp "$DESKTOP_FILE" "$DESK/anonimizador.desktop"
  chmod +x "$DESK/anonimizador.desktop"
  gio set "$DESK/anonimizador.desktop" metadata::trusted true 2>/dev/null || true
fi

if [ "${XDG_SESSION_TYPE:-x11}" != "wayland" ] && ! ldconfig -p 2>/dev/null | grep -q "libxcb-cursor.so.0"; then
  printf "\n  Dica: para abrir em janela própria (em vez do navegador), rode: sudo apt install libxcb-cursor0\n"
fi
printf "\n  \033[32mPronto! O Anonimizador está no menu de aplicativos e na Área de Trabalho.\033[0m\n\n"
( cd "$DEST" && setsid nohup "$VPY" "$DEST/app.py" &) >/dev/null 2>&1 </dev/null
sleep 2
