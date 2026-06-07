# Reolink → ONVIF → MQTT → HomeKit motion stack

Folds each camera's `PeopleDetect` + `VehicleDetect` ONVIF events into a
per-camera motion topic that `homebridge-camera-ffmpeg` listens on.

Handles any number of cameras with no per-camera config: the bridge subscribes
to the detection topics across all cameras using an MQTT wildcard, reads the
camera name from the topic, and republishes to `homebridge/cam/<cameraName>`.

```
cam-motion-stack/
├─ docker-compose.yml
├─ config/
│  └─ production.json          # YOU create this (onvif-mqtt config)
├─ mosquitto/
│  └─ config/mosquitto.conf
└─ detect-bridge/
   ├─ Dockerfile
   ├─ requirements.txt
   └─ mqtt_bridge.py
```

## 1. Add your onvif-mqtt config

Create `config/production.json` (see the onvif-mqtt README). Set its
`mqtt.broker_host` to `tcp://mosquitto:1883` so it talks to the broker in
this stack, and `topic_root` to `camera`.

## 2. Check the source topics + payload

The bridge defaults assume the camera is named `backHouse` and that a
detection sends `true`. Bring up mosquitto + onvif-mqtt first and watch:

```
docker compose up -d mosquitto onvif-mqtt
mosquitto_sub -h <docker-host-ip> -t 'camera/#' -v
```

Trigger the camera. Confirm the real topic names and the "on" payload, then
adjust `SOURCE_TOPICS` / `ON_VALUES` in `docker-compose.yml` if needed.

## 3. Bring up the whole stack

```
docker compose up -d --build
docker compose logs -f detect-bridge
```

## 4. Point camera-ffmpeg at it

In your Homebridge `homebridge-camera-ffmpeg` config (Homebridge runs
separately, on the host). Each camera's `motionTopic` is
`homebridge/cam/<its name>` — the name must match the camera key in
onvif-mqtt's `production.json`:

```json
{
  "platform": "Camera-ffmpeg",
  "mqtt": "<docker-host-ip>",
  "cameras": [
    {
      "name": "backHouse",
      "motion": true,
      "motionTimeout": 15,
      "videoConfig": { "source": "-i rtsp://user:pass@cam-ip:554/..." },
      "mqtt": { "motionTopic": "homebridge/cam/backHouse", "motionMessage": "ON" }
    },
    {
      "name": "frontDoor",
      "motion": true,
      "motionTimeout": 15,
      "videoConfig": { "source": "-i rtsp://user:pass@cam2-ip:554/..." },
      "mqtt": { "motionTopic": "homebridge/cam/frontDoor", "motionMessage": "ON" }
    }
  ]
}
```

`motionTimeout: 15` means the sensor auto-resets 15s after firing, so the
bridge only needs to publish ON. Recording (HKSV) is enabled separately in
the Home app and needs `"unbridge": true` on the camera plus an Apple home hub.
