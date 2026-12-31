import os
import time
import json
import socket
import fcntl
import struct
import urllib.request
import urllib.parse


LOG_FILE = "/var/log/linux-monitor/cd_commands.log"
SLACK_CONFIG = "/etc/linux-monitor/slack.env"

HOSTNAME = socket.gethostname()

def get_interface_ip(interface):
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        ip = fcntl.ioctl(
            sock.fileno(),
            0x8915,  # SIOCGIFADDR
            struct.pack('256s', interface[:15].encode('utf-8'))
        )[20:24]

        sock.close()
        return socket.inet_ntoa(ip)

    except OSError:
        return "Unknown"

SERVER_IP = get_interface_ip("ens160")

def load_webhook():
    with open(SLACK_CONFIG) as f:
        for line in f:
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
def process_line(line):

    parts = line.rstrip("\n").split("\x1f", 7)

    if len(parts) != 8:
        return

    timestamp, username, uid, auid, tty, oldpwd, newpwd, command = parts

    message = (
        f":file_folder: *LINUX CD COMMAND DETECTED*\n"
        f"*Server Name:* {HOSTNAME}\n"
        f"Server IP: `{SERVER_IP}`\n"
        f"*User:* {username}\n"
        f"*UID:* {uid}\n"
        f"*AUID:* {auid}\n"
        f"*TTY:* {tty}\n"
        f"*Command:* {command}\n"
        f"*Previous Directory:* {oldpwd}\n"
        f"*Current Directory:* {newpwd}\n"
        f"*Time:* {timestamp}"
    )

    send_slack(message)


def monitor():

    print("CD monitoring started", flush=True)

    with open(LOG_FILE, "r") as f:

        f.seek(0, os.SEEK_END)

        while True:

            line = f.readline()

            if line:
                process_line(line)
            else:
                time.sleep(0.1)


if __name__ == "__main__":
    monitor()
