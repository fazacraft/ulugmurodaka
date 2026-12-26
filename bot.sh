#!/bin/sh
# Botni fonda boshqarish:  ./bot.sh start | stop | restart | status | log
cd "$(dirname "$0")" || exit 1
PIDFILE=data/bot.pid
running() { [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }

case "$1" in
  start)
    if running; then echo "allaqachon ishlayapti (pid $(cat "$PIDFILE"))"; exit 0; fi
    [ -f .env ] || { echo ".env yo'q: cp .env.example .env qilib to'ldiring"; exit 1; }
    mkdir -p data
    nohup .venv/bin/python main.py >> data/bot.log 2>&1 &
    echo $! > "$PIDFILE"
    # Bot ishlab turganda Mac uxlamasin (qopqoq yopilsa baribir uxlaydi)
    nohup /usr/bin/caffeinate -is -w $! > /dev/null 2>&1 &
    echo "ishga tushdi (pid $(cat "$PIDFILE")), log: data/bot.log"
    ;;
  stop)
    if running; then
      kill "$(cat "$PIDFILE")"
      for _ in 1 2 3 4 5 6 7 8 9 10; do running || break; sleep 1; done
      running && kill -9 "$(cat "$PIDFILE")"
      echo "to'xtatildi"
    else
      echo "ishlamayapti"
    fi
    rm -f "$PIDFILE"
    ;;
  restart) "$0" stop; "$0" start ;;
  status) if running; then echo "ishlayapti (pid $(cat "$PIDFILE"))"; else echo "ishlamayapti"; fi ;;
  log) tail -n "${2:-40}" data/bot.log ;;
  *) echo "foydalanish: $0 start|stop|restart|status|log [n]"; exit 2 ;;
esac
