#!/usr/bin/env python3
"""Fold per-camera onvif-mqtt detection topics into per-camera camera-ffmpeg motion topics.

Subscribes with a wildcard to a chosen set of detection topics across ALL cameras
(e.g. PeopleDetect + VehicleDetect). When any fires, it republishes a single "ON"
to that camera's own motion topic: {OUT_PREFIX}/{cameraName}. Reset is handled by
camera-ffmpeg's motionTimeout, so this only ever publishes "ON".

Scales to any number of cameras with no per-camera config -- the camera name is
read straight out of the MQTT topic. Configure via environment variables.
"""
import os
import sys
import json
from collections import defaultdict
import paho.mqtt.client as mqtt

BROKER = os.environ.get("MQTT_BROKER", "mosquitto")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
USER = os.environ.get("MQTT_USER") or None
PASS = os.environ.get("MQTT_PASS") or None

# onvif-mqtt's topic_root (the part before the camera name).
TOPIC_ROOT = os.environ.get("TOPIC_ROOT", "camera").strip("/")

# Detection paths under each camera to react to (comma-separated, NO camera name).
DETECT_SUFFIXES = [s.strip().strip("/") for s in os.environ.get(
    "DETECT_SUFFIXES",
    "RuleEngine/MyRuleDetector/PeopleDetect,RuleEngine/MyRuleDetector/VehicleDetect",
).split(",") if s.strip()]

# Output: republishes to {OUT_PREFIX}/{cameraName}.
# ON when the first detection for a camera goes true; OFF when the last goes false.
OUT_PREFIX = os.environ.get("OUT_PREFIX", "homebridge/cam").strip("/")
OUT_ON = os.environ.get("OUT_ON", "ON")
OUT_OFF = os.environ.get("OUT_OFF", "OFF")

# Payload handling. onvif-mqtt sends JSON like
#   {"eventProperty":"Changed","dataName":"State","dataValue":true}
# so the detection boolean is read out of STATE_FIELD. For cameras that send a
# plain string instead (e.g. "true"/"ON"), ON_VALUES is used as a fallback.
STATE_FIELD = os.environ.get("STATE_FIELD", "dataValue")
ON_VALUES = {v.strip().lower() for v in os.environ.get("ON_VALUES", "true,1,on").split(",")}
OFF_VALUES = {v.strip().lower() for v in os.environ.get("OFF_VALUES", "false,0,off").split(",")}

ROOT_DEPTH = len(TOPIC_ROOT.split("/"))  # topic index where the camera name sits


def _classify(value):
    """Map a scalar to True (on), False (off), or None (unrecognized)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ON_VALUES:
            return True
        if low in OFF_VALUES:
            return False
    return None


def detection_state(raw):
    """True = started, False = ended, None = unrecognized (leave state as-is)."""
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return _classify(raw)                          # plain-string camera
    if isinstance(obj, dict):
        return _classify(obj.get(STATE_FIELD))         # None if field absent
    return _classify(obj)


def log(*a):
    print(*a, flush=True)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        log(f"Connect failed: {reason_code}")
        return
    for suffix in DETECT_SUFFIXES:
        topic = f"{TOPIC_ROOT}/+/{suffix}"   # + matches any camera name
        client.subscribe(topic)
        log(f"Subscribed: {topic}")
    log(f"Republishing detections -> {OUT_PREFIX}/<camera> = {OUT_ON!r}")


def camera_from_topic(topic):
    parts = topic.split("/")
    return parts[ROOT_DEPTH] if len(parts) > ROOT_DEPTH else None


def detection_key(topic):
    """The path after the camera name, used to track each detection type."""
    return "/".join(topic.split("/")[ROOT_DEPTH + 1:])


# Per-camera set of currently-active detection types. The camera's motion
# sensor is ON while this set is non-empty, OFF when it empties.
active = defaultdict(set)


def on_message(client, userdata, msg):
    raw = msg.payload.decode(errors="ignore").strip()
    cam = camera_from_topic(msg.topic)
    if not cam:
        log(f"skip (no camera name in topic): {msg.topic}")
        return

    key = detection_key(msg.topic)
    state = detection_state(raw)
    if state is None:                        # unrecognized -> don't touch state
        log(f"{cam}: {key} unrecognized payload, ignored")
        return
    was_active = bool(active[cam])

    if state:
        active[cam].add(key)
    else:
        active[cam].discard(key)
    now_active = bool(active[cam])

    out = f"{OUT_PREFIX}/{cam}"
    if now_active and not was_active:        # first detection -> ON
        client.publish(out, OUT_ON)
        log(f"{cam}: {key} ON  -> {out} {OUT_ON!r}  active={sorted(active[cam])}")
    elif was_active and not now_active:      # last one cleared -> reset
        client.publish(out, OUT_OFF)
        log(f"{cam}: {key} off -> {out} {OUT_OFF!r}  (reset)")
    else:                                    # change that doesn't flip the sensor
        log(f"{cam}: {key} {'on' if state else 'off'}  active={sorted(active[cam])}")


def main():
    if not DETECT_SUFFIXES:
        log("No DETECT_SUFFIXES configured. Exiting.")
        sys.exit(1)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if USER:
        client.username_pw_set(USER, PASS)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log(f"Connecting to {BROKER}:{PORT}")
    client.connect(BROKER, PORT, 60)
    client.loop_forever()  # auto-reconnects on connection loss


if __name__ == "__main__":
    main()
