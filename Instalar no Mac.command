#!/bin/bash
# Anonymizer installer for macOS.
# Installs into ~/Library/Application Support/Anonimizador, creates the app in
# ~/Applications and an alias on the Desktop.

cd "$(dirname "$0")"
SRC="$(pwd)/app"
DEST="$HOME/Library/Application Support/Anonimizador"
APP="$HOME/Applications/Anonimizador.app"

step() { printf "\n  \033[36m[%s/5] %s\033[0m\n" "$1" "$2"; }
fail() {
  printf "\n  \033[31mNão foi possível concluir a instalação.\n  %s\033[0m\n\n" "$1"
  read -r -p "  Pressione Enter para fechar " _
  exit 1
}

find_python() {
  for c in python3 python ${CONDA_PREFIX:+"$CONDA_PREFIX/bin/python"}; do
    p="$(command -v "$c" 2>/dev/null)" || continue
    [ "$p" = "/usr/bin/python3" ] && continue   # Apple stub that asks to install the Xcode tools
    if "$p" -c 'import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,15) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  for p in \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
    /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
    /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3 \
    /usr/local/bin/python3.12 /usr/local/bin/python3; do
    if [ -x "$p" ] && "$p" -c 'import sys, venv, ensurepip; sys.exit(0 if (3,11) <= sys.version_info[:2] < (3,15) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

clear
printf "\n  \033[1mAnonimizador — instalação\033[0m\n"
printf "  Isso leva alguns minutos e só precisa ser feito uma vez.\n"

# 1. Python -----------------------------------------------------------------
step 1 "Verificando o Python"
PY="$(find_python)"
if [ -z "$PY" ]; then
  echo "      Python não encontrado. Baixando o instalador oficial do Python 3.12…"
  PKG="/tmp/python-3.12.10.pkg"
  curl -fL --progress-bar -o "$PKG" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-macos11.pkg" \
    || fail "Não consegui baixar o Python. Verifique a internet."
  echo "      Siga as telas do instalador do Python que vão abrir."
  open -W "$PKG"
  PY="$(find_python)" || fail "O Python não foi instalado. Rode este instalador de novo."
fi
echo "      Usando $PY"

# 2. Files -----------------------------------------------------------------
step 2 "Copiando os arquivos do programa"
pkill -f "anonimizador/app.py" 2>/dev/null; pkill -f "Anonimizador/app.py" 2>/dev/null; sleep 1  # close a running copy
mkdir -p "$DEST"
# remove files of older versions, keep only the Python environment (.venv)
find "$DEST" -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} +
cp -R "$SRC/." "$DEST/" || fail "Não consegui copiar os arquivos."

# 3. Dependencies -------------------------------------------------------
step 3 "Instalando os componentes (pode demorar alguns minutos)"
if ! { [ -f "$DEST/.venv/pyvenv.cfg" ] && "$DEST/.venv/bin/python" -m pip --version >/dev/null 2>&1; }; then
  rm -rf "$DEST/.venv"
  "$PY" -m venv "$DEST/.venv" || fail "Não consegui criar o ambiente do programa."
fi
VPY="$DEST/.venv/bin/python"
"$VPY" -m pip install --upgrade pip --quiet --disable-pip-version-check
"$VPY" -m pip install -r "$DEST/requirements.txt" --quiet --disable-pip-version-check \
  || fail "Falha ao instalar os componentes. Verifique a internet e tente de novo."

# 4. Model ------------------------------------------------------------------
step 4 "Baixando o modelo de português (cerca de 550 MB, só desta vez)"
"$VPY" -c "import spacy.util, sys; sys.exit(0 if spacy.util.is_package('pt_core_news_lg') else 1)" 2>/dev/null \
  || "$VPY" -m spacy download pt_core_news_lg \
  || fail "Falha ao baixar o modelo. Verifique a internet e tente de novo."

# 5. App and alias -------------------------------------------------------
step 5 "Criando o aplicativo"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$DEST/icons/anonymizer.icns" "$APP/Contents/Resources/AppIcon.icns"
cat > "$APP/Contents/MacOS/Anonimizador" <<EOF
#!/bin/bash
cd "$DEST"
exec "$VPY" "$DEST/app.py"
EOF
chmod +x "$APP/Contents/MacOS/Anonimizador"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Anonimizador</string>
  <key>CFBundleDisplayName</key><string>Anonimizador</string>
  <key>CFBundleIdentifier</key><string>local.anonimizador</string>
  <key>CFBundleExecutable</key><string>Anonimizador</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF
touch "$APP"
rm -f "$HOME/Desktop/Anonimizador"
osascript -e "tell application \"Finder\" to make alias file to (POSIX file \"$APP\") at desktop" >/dev/null 2>&1 \
  || ln -sf "$APP" "$HOME/Desktop/Anonimizador"

printf "\n  \033[32mPronto! O Anonimizador está na sua Mesa e na pasta Aplicativos.\033[0m\n"
printf "  Abrindo o programa…\n\n"
open "$APP"
sleep 2
