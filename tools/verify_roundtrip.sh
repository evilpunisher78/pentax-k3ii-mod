#!/usr/bin/env bash
# Beweist, dass ein re-encryptetes Image vom echten pfwtool korrekt
# zum erwarteten gepatchten dec zurueck-entschluesselt wird.
# Nutzung: verify_roundtrip.sh <patched_enc.bin> <erwartetes_patched_dec.bin>
set -euo pipefail
ENC="${1:?re-encryptetes Image fehlt}"
EXP="${2:?erwartetes dec fehlt}"
TMP="$(mktemp)"
pfwtool -i "$ENC" -o "$TMP"
if cmp -s "$TMP" "$EXP"; then
  echo "OK: pfwtool($ENC) == $EXP  -> Re-Encryption gueltig."
else
  echo "FEHLER: Unterschied gefunden:"; cmp "$TMP" "$EXP" | head || true
  rm -f "$TMP"; exit 1
fi
rm -f "$TMP"
