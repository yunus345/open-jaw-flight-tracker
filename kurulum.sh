#!/bin/sh
# Kurulum (macOS / Linux): proje klasöründe sanal ortam (.venv) oluşturur ve
# bağımlılıkları kurar. Sisteme global hiçbir şey kurmaz.
#   sh kurulum.sh
set -e
cd "$(dirname "$0")"

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        PY="$c"
        break
    fi
done
if [ -z "$PY" ]; then
    echo "Python 3.10 veya üstü bulunamadı. https://www.python.org/downloads/ adresinden kur, sonra tekrar çalıştır."
    exit 1
fi
echo "Python: $("$PY" --version) ($(command -v "$PY"))"

if [ ! -x .venv/bin/python ]; then
    echo "Sanal ortam oluşturuluyor (.venv)..."
    "$PY" -m venv .venv
fi
echo "Bağımlılıklar kuruluyor (requirements.txt)..."
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

if .venv/bin/python -m unittest discover -s tests >/dev/null 2>&1; then
    echo "Testler geçti."
else
    echo "UYARI: testler geçmedi. Ayrıntı: .venv/bin/python -m unittest discover -s tests -v"
fi

if [ ! -f config.yaml ]; then
    printf "\nconfig.yaml yok. Şimdi sihirbazla oluşturulsun mu? [E/h] "
    read -r ans || ans=h
    case "$ans" in
        [hHnN]*) echo "Sonra: .venv/bin/python ayarla.py (veya config.example.yaml'ı config.yaml olarak kopyala)" ;;
        *) .venv/bin/python ayarla.py ;;
    esac
fi

echo
echo "Kurulum tamam. Kullanım:"
echo "  .venv/bin/python main.py --dry-run   # kaç istek atılacak"
echo "  .venv/bin/python main.py --mini      # küçük deneme taraması"
echo "  .venv/bin/python main.py             # tam tarama"
echo "  .venv/bin/python zamanla.py          # her gün otomatik çalıştır"
