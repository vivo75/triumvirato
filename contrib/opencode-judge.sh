#!/usr/bin/env bash
# Giudice esterno: prompt su stdin, risposta su stdout. Uso: opencode-judge.sh [modello]
# Il prompt contiene testo non fidato e opencode è un agente: permessi tutti negati
# (valgono solo con --standalone) e, per sicurezza, bwrap senza accesso a casa e progetto.
set -euo pipefail
model=${1:-opencode-go/deepseek-v4.1-flash#high}
args=(--die-with-parent --unshare-pid --new-session
      --ro-bind /usr /usr --ro-bind /etc /etc
      --symlink usr/bin /bin --symlink usr/sbin /sbin
      --symlink usr/lib /lib --symlink usr/lib64 /lib64
      --ro-bind-try /run/systemd/resolve /run/systemd/resolve
      --proc /proc --dev /dev --tmpfs /tmp --tmpfs "$HOME"
      --ro-bind "$HOME/.opencode" "$HOME/.opencode")
# Accesso e stato di opencode (le sessioni, prompt compresi, restano nel suo database).
for dir in .local/share/opencode .local/state/opencode .cache/opencode; do
    mkdir -p "$HOME/$dir"
    args+=(--bind "$HOME/$dir" "$HOME/$dir")
done
args+=(--ro-bind-try "$HOME/.config/opencode" "$HOME/.config/opencode"
       --setenv OPENCODE_CONFIG_CONTENT '{"permission":{"*":"deny"}}'
       --chdir /tmp)
exec bwrap "${args[@]}" -- "$HOME/.opencode/bin/opencode" run --standalone -m "$model"
