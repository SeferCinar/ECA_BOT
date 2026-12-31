"""Speaks the worker protocol without YouTube. The searched text says how to behave."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path


def send(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def track(title):
    # The artist tells the tests which process answered.
    return {"key": "yt:x", "title": title, "artist": str(os.getpid())}


def cards(subtitle):
    album = {"ref": "MPREb_x", "title": "Album", "subtitle": subtitle, "thumbnail": "https://t"}
    return [{"kind": "song", "track": track("Song")}, {"kind": "album"} | album]


def start_child(path):
    """A program that outlives its worker. As in the real worker it only shares stderr."""
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.DEVNULL
    )
    with open(path, "a", encoding="utf-8") as pids:
        pids.write(f"{child.pid}\n")


def answer(number, op, args):
    if op == "check":  # its behaviour comes from the environment, it has no text
        text = os.environ.get("ECA_TEST_CHECK", "")
    else:
        text = (
            args["track"]["title"]
            if op == "resolve"
            else args.get("query") or args.get("video_id", "")
        )
    command, _, value = text.partition(":")
    extra = {}
    match command:
        case "hang":
            return
        case "hang-with-child":
            start_child(value)
            return
        case "crash-with-child":
            start_child(value)
            os._exit(3)
        case "hang-once":  # answers only in the process after the one that hung
            if not Path(value).exists():
                Path(value).touch()
                return
        case "crash":
            sys.stderr.write("fatal https://a/v?sig=SECRET\n")
            sys.stderr.flush()
            os._exit(3)
        case "complain":
            sys.stderr.write("the cookie file has no usable line, https://a/v?sig=SECRET\n")
            sys.stderr.flush()
        case "crash-once":
            if not Path(value).exists():
                Path(value).touch()
                os._exit(3)
        case "wait-for":
            while not Path(value).exists():
                threading.Event().wait(0.01)
        case "garbage":
            for line in (
                "not json",
                "5",
                "[]",
                "{}",
                '{"id": [1], "ok": 1}',
                '{"id": 999, "ok": 1}',
            ):
                send(line)
            send(json.dumps({"id": number}))
        case "noise":  # more than a pipe holds
            sys.stderr.write(("x" * 100 + "\n") * 5000)
            sys.stderr.flush()
        case "error":
            send(json.dumps({"id": number, "error": value}))
            return
        case "error+warning":
            message, warning = value.split("|")
            send(json.dumps({"id": number, "error": message, "warnings": [warning]}))
            return
        case "warning":
            extra = {"warnings": [value]}
        case "raw-warnings":
            extra = {"warnings": json.loads(value)}
        case "malformed":
            send(json.dumps({"id": number, "ok": {"tracks": [{"nonsense": 1}]}}))
            return
        case "hurry":
            text = f"hurry={args['hurry']}"
        case "env":
            text = os.environ.get(value, "missing")
    tracks = [track(text)] * (500 if command == "big" else 1)
    if op == "resolve":
        ok = {"url": "https://a/v", "headers": {"A": "b"}, "track": track(text), "expires_at": 9.0}
    elif op == "check":
        ok = {"problem": os.environ.get("ECA_TEST_PROBLEM") or None, "login": True}
    elif op == "home":
        ok = {"sections": [{"title": "Row", "cards": cards("x")}]}
    elif op == "lyrics":
        ok = {"text": None if text == "none" else f"line of {text}", "source": "LyricFind"}
    elif op == "find":
        ok = {"cards": cards(f"{args['kind']} {args['limit']}")}
    else:
        ok = {"title": "List", "tracks": tracks}
    send(json.dumps({"id": number, "ok": ok, **extra}))


for line in sys.stdin:
    request = json.loads(line)
    threading.Thread(
        target=answer, args=(request["id"], request["op"], request["args"]), daemon=True
    ).start()
os._exit(0)
