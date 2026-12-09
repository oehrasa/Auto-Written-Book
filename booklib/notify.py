"""Best-effort desktop notifications (never raises, never required)."""
import json
import os
import shutil
import subprocess
import sys


def _candidate_commands(title: str, message: str) -> list[list[str]]:
    if sys.platform == "darwin":
        script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
        return [["osascript", "-e", script]]
    if os.name == "nt":
        safe_title = title.replace("'", "''")
        safe_message = message.replace("'", "''")
        script = (
            "[System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms') | Out-Null; "
            "$n = New-Object System.Windows.Forms.NotifyIcon; "
            "$n.Icon = [System.Drawing.SystemIcons]::Information; "
            "$n.Visible = $true; "
            f"$n.ShowBalloonTip(5000, '{safe_title}', '{safe_message}', "
            "[System.Windows.Forms.ToolTipIcon]::Info); Start-Sleep -Seconds 5; $n.Dispose()"
        )
        return [["powershell", "-NoProfile", "-Command", script]]
    return [
        ["notify-send", title, message],
        ["zenity", "--notification", "--text", f"{title}: {message}"],
    ]


def notify(title: str, message: str, runner=subprocess.run) -> str | None:
    """Show a notification if the platform tooling exists; return the tool used."""
    for command in _candidate_commands(title, message):
        if shutil.which(command[0]) is None:
            continue
        try:
            runner(command, check=False, timeout=10, capture_output=True)
            return command[0]
        except Exception:
            continue
    return None
