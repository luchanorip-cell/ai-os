#!/bin/sh
# Приветствие при первом входе (уведомление LXQt)
M="$HOME/.config/aios/welcome-shown"
[ -f "$M" ] && exit 0
case "$LANG" in en*) T="Welcome to AI-OS"; B="Super+Space — AI chat · Super+E — files · Super+T — terminal";;
  *) T="Добро пожаловать в ИИ-ОС"; B="Super+Space — чат с ИИ · Super+E — проводник · Super+T — терминал";; esac
command -v notify-send >/dev/null && notify-send -a "ИИ-ОС" -i aios-logo -t 9000 "$T" "$B" || \
  dbus-send --session --dest=org.freedesktop.Notifications --type=method_call /org/freedesktop/Notifications \
   org.freedesktop.Notifications.Notify string:"ИИ-ОС" uint32:0 string:aios-logo string:"$T" string:"$B" array:string: dict:string:variant: int32:9000
mkdir -p "$(dirname "$M")" && touch "$M"
