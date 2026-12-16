#!/bin/sh
# elParet: pacchetto di rilascio elparet-<versione>.zip dal commit corrente (solo i file del repository, niente .env né credenziali).
# Uso: scripts/rilascio.sh v26.12   ->   dist/elparet-v26.12.zip
set -e
V="${1:?indica la versione, es. v26.12}"
cd "$(dirname "$0")/.."
mkdir -p dist
git archive --format=zip --prefix="elparet-$V/" -o "dist/elparet-$V.zip" HEAD
echo "dist/elparet-$V.zip"
