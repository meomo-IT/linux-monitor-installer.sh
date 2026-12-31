#!/usr/bin/env python3

import os
import re
import json
import time
import pwd
import socket
import subprocess
import fcntl
import struct
import urllib.request
from datetime import datetime

AUDIT_LOG = "/var/log/audit/audit.log"
SLACK_CONFIG = "/etc/linux-monitor/slack.env"

HOSTNAME = socket.gethostname()

def get_server_ip():
    try:
        result = subprocess.check_output(
            ["ip", "-4", "route", "get", "1.1.1.1"],
            stderr=subprocess.DEVNULL
        ).decode()

        for item in result.split():
            if item == "src":
                return result.split()[result.split().index(item) + 1]

    except Exception:
        return "Unknown"
        
SERVER_IP = get_server_ip()

def load_webhook():
    with open(SLACK_CONFIG, "r") as f:
        for line in f:
            line = line.strip()

            if line.startswith("SLACK_WEBHOOK_URL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")

    raise RuntimeError("Slack Webhook not found")


SLACK_WEBHOOK = load_webhook()

def load_slack_channel():

    with open(SLACK_CONFIG, "r") as f:

        for line in f:

            line = line.strip()

            if line.startswith("SLACK_CHANNEL_URL="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")

    raise RuntimeError("Slack Channel not found")


SLACK_CHANNEL = load_slack_channel()

def send_slack(message):

    payload = {
        "channel": SLACK_CHANNEL,
        "username": "Linux Monitor",
        "text": message,
    }

    data = urllib.parse.urlencode({
        "payload": json.dumps(payload, ensure_ascii=False)
    }).encode("utf-8")

    request = urllib.request.Request(
        SLACK_WEBHOOK,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            result = response.read().decode("utf-8")

            if result != "ok":
                print(f"Slack rejected message: {result}", flush=True)
                return False

            return True


    except Exception as e:
        print(f"Slack error: {e}", flush=True)
        return False

def get_field(line, field):

    match = re.search(
        r'(?<![a-zA-Z0-9_])' + re.escape(field) + r'=("[^"]*"|\S+)',
        line
    )

    return match.group(1).strip('"') if match else None


def parse_arguments(line):

    pattern = r'a(\d+)=("(?:\\.|[^"])*"|[^\s]+)'
    matches = re.findall(pattern, line)

    arguments = []

    for index, value in matches:

        if value.startswith('"') and value.endswith('"'):
            value = value[1:-1]

        value = value.replace(r'\"', '"')
        value = value.replace(r'\\', '\\')

        arguments.append((int(index), value))

    arguments.sort(key=lambda x: x[0])

    return [value for _, value in arguments]


def get_username(auid):

    try:
        return pwd.getpwuid(int(auid)).pw_name
    except Exception:
        return "UNKNOWN"


def process_event(event):

    syscall = event.get("SYSCALL", "")
    execve = event.get("EXECVE", "")
    cwd = event.get("CWD", "")

    # Only Process command_exec
    if 'key="command_exec"' not in syscall:
        return

    # Proccess Success!
    if get_field(syscall, "success") != "yes":
        return

    auid = get_field(syscall, "auid")
    tty = get_field(syscall, "tty")

    # ingor System process!
    if not auid or auid == "4294967295":
        return

    # Get session terminal interaction
    if not tty or not tty.startswith("pts"):
        return

    pid = get_field(syscall, "pid")
    ppid = get_field(syscall, "ppid")
    uid = get_field(syscall, "uid")

    executable = get_field(syscall, "exe")
    # Ignore helper processes
    IGNORE_EXECUTABLES = {
        "/usr/bin/less",
        "/bin/less",
        "/usr/bin/more",
        "/bin/more",
        "/usr/bin/id",
        "/usr/bin/dash",
        "/usr/bin/pager",
        "/bin/pager",
        "/usr/bin/clear_console",
        "/usr/sbin/unix_chkpwd",
        "/usr/bin/run-parts",
        "/usr/bin/curl",
        "/usr/bin/sed",
        "/usr/bin/tr",
        "/usr/bin/cut",
        "/usr/bin/getopt",
        "/usr/bin/hostname",
        "/usr/bin/uname",
        "/usr/bin/date",
        "/usr/bin/python3.10",
    }


    if executable in IGNORE_EXECUTABLES:
       return

    # Always keep sudo commands
    if executable == "/usr/bin/sudo":
      pass

    # Ignore su command
    elif executable in ("/usr/bin/su", "/bin/su"):
      return

    # Ignore groups command
    elif executable == "/usr/bin/groups":
      return

    # Ignore bash spawned as root
    elif executable in ("/usr/bin/bash", "/bin/bash"):
        if uid == "0" and tty.startswith("pts"):
          return
    cwd_path = get_field(cwd, "cwd")

    arguments = parse_arguments(execve)
    # ==========================================
    # Ignore unnecessary login initialization
    # ==========================================

    # Ignore login shell initialization
    if executable in ("/usr/bin/bash", "/bin/bash"):
        if arguments and arguments[0] in ("-bash", "--login"):
          return

    # Ignore locale initialization
    if executable in (
        "/usr/bin/locale-check",
        "/usr/bin/locale"
    ):
     return

    # Ignore dircolors initialization
    if executable == "/usr/bin/dircolors":
        if len(arguments) > 1 and arguments[1] == "-b":
          return

    # Ignore lesspipe initialization
    if executable in ("/usr/bin/dash", "/bin/dash"):
        if any("/usr/bin/lesspipe" in arg for arg in arguments):
          return

    # Ignore basename / dirname used by lesspipe
    if executable in ("/usr/bin/basename", "/usr/bin/dirname"):
        if arguments and arguments[-1] == "/usr/bin/lesspipe":
          return

    if not arguments:
        command = executable or "UNKNOWN"
    else:
        command = " ".join(arguments)

    username = get_username(auid)

    timestamp = event["id"].split(":")[0]

    try:
        event_time = datetime.fromtimestamp(
            float(timestamp)
        ).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        event_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    message = (
        f":rotating_light: *LINUX COMMAND EXECUTION*\n"
        f"Server Name: `{HOSTNAME}`\n"
        f"Server IP: `{SERVER_IP}`\n"
        f"User: `{username}`\n"
        f"AUID: `{auid}`\n"
        f"UID: `{uid}`\n"
        f"TTY: `{tty}`\n"
        f"Command: `{command}`\n"
        f"Executable: `{executable}`\n"
        f"Working Directory: `{cwd_path}`\n"
        f"PID: `{pid}`\n"
        f"PPID: `{ppid}`\n"
        f"Time: `{event_time}`"
    )

    send_slack(message)

def monitor_audit():
    pending_events = {}

    print("Linux command monitoring started", flush=True)

    with open(AUDIT_LOG, "r") as f:
        f.seek(0, os.SEEK_END)

        while True:
            now = time.time()

            # Read new log audit
            line = f.readline()

            if line:
                match = re.search(r'msg=audit\(([^)]+)\):', line)

                if match:
                    event_id = match.group(1)
                    record_type = get_field(line, "type")

                    if record_type:
                        if event_id not in pending_events:
                            pending_events[event_id] = {
                                "id": event_id,
                                "created": now,
                                "last_seen": now
                            }

                        pending_events[event_id][record_type] = line
                        pending_events[event_id]["last_seen"] = now

            # Check event waiting process
            now = time.time()

            for eid, event in list(pending_events.items()):

                # Waiting 0.5s
                if now - event["last_seen"] >= 0.5:

                    if "SYSCALL" in event and "EXECVE" in event:
                        process_event(event)

                    pending_events.pop(eid, None)

            if not line:
                time.sleep(0.1)

if __name__ == "__main__":
    monitor_audit()
