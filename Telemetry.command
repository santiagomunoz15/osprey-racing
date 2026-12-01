#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Create the project Python environment first. See docs/setup.md."
  read -r -p "Press Enter to close. "
  exit 1
fi
.venv/bin/python scripts/telemetry-gui.py
launcher_status=$?
if [ "$launcher_status" -ne 0 ]; then
  read -r -p "The launcher exited with an error. Press Enter to close. "
  exit "$launcher_status"
fi

# Finder opens .command files in a dedicated Terminal window. Close only that
# window, identified by its TTY, after the shell has exited. Leave other tabs alone.
if [ "$TERM_PROGRAM" = "Apple_Terminal" ] && [ -t 0 ]; then
  launcher_tty=$(tty)
  /usr/bin/osascript - "$launcher_tty" >/dev/null 2>&1 <<'APPLESCRIPT' &
on run argv
  delay 1
  tell application "Terminal"
    repeat with launcherWindow in windows
      if (count of tabs of launcherWindow) is 1 then
        if (tty of (selected tab of launcherWindow)) is (item 1 of argv) then
          close launcherWindow
          exit repeat
        end if
      end if
    end repeat
  end tell
end run
APPLESCRIPT
fi
exit 0
