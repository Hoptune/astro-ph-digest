#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p dist
cp worker.mjs dist/_worker.js
