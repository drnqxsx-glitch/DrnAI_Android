#!/data/data/com.termux/files/usr/bin/bash
# Termux launcher menu for Telegram AI Bot v2.45
cd "$(dirname "$0")" || exit 1

while true; do
  clear
  echo "======================================"
  echo "       TELEGRAM AI BOT - TERMUX"
  echo "======================================"
  echo "  2.45  اجرای ربات تلگرام"
  echo "  1     نصب / به‌روزرسانی کتابخانه‌ها"
  echo "  0     خروج"
  echo "--------------------------------------"
  read -r -p "انتخاب: " choice

  case "$choice" in
    2.45)
      if [ ! -f ".env" ]; then
        echo "خطا: فایل .env پیدا نشد. آن را از نسخه قبلی کپی کن یا بساز."
        read -r -p "برای ادامه Enter بزن..." _
        continue
      fi
      python bot.py
      echo
      read -r -p "ربات متوقف شد. برای بازگشت به منو Enter بزن..." _
      ;;
    1)
      python -m pip install -r requirements.txt
      echo
      read -r -p "برای بازگشت Enter بزن..." _
      ;;
    0)
      exit 0
      ;;
    *)
      echo "گزینه نامعتبر است."
      sleep 1
      ;;
  esac
done
