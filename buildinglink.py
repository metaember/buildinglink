"""BuildingLink delivery checker.

Authenticates via OIDC web login flow, then fetches open deliveries
from the event log REST API. Can optionally publish to MQTT for
Home Assistant auto-discovery.

Usage:
    # Just fetch deliveries as JSON
    buildinglink

    # Fetch and publish to MQTT for Home Assistant
    buildinglink --mqtt

    # Run on a loop (useful in Docker)
    buildinglink --mqtt --interval 900

    # Debug output
    buildinglink --debug
"""

from __future__ import annotations

import html as html_mod
import json
import logging
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone

import httpx

log = logging.getLogger("buildinglink")

AUTH_BASE = "https://auth.buildinglink.com"
LOGIN_PAGE = "https://www.buildinglink.com/v2/global/login/login.aspx"
DELIVERIES_URL = "https://eventlog-us1.buildinglink.com/event-log/resident"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def _extract_hidden_inputs(page_html: str) -> dict[str, str]:
    """Extract hidden form fields from HTML."""
    inputs: dict[str, str] = {}
    for tag in re.findall(r"<input[^>]+>", page_html):
        if 'type="hidden"' not in tag and "type='hidden'" not in tag:
            continue
        name = re.search(r'name=["\']([^"\']+)["\']', tag)
        value = re.search(r'value=["\']([^"\']*)["\']', tag)
        if name:
            inputs[name.group(1)] = html_mod.unescape(value.group(1)) if value else ""
    return inputs


def authenticate(username: str, password: str) -> str:
    """Authenticate via OIDC web login flow. Returns an access_token."""
    log.debug("Starting OIDC login flow...")
    with httpx.Client(follow_redirects=True, timeout=15) as client:
        # Step 1: Hit login page, extract auth server redirect
        r = client.get(LOGIN_PAGE)
        match = re.search(rb'(https://auth\.buildinglink\.com[^"\';\s]+)', r.content)
        if not match:
            raise AuthError("Could not find auth URL in login page")
        auth_url = match.group(1).decode()
        log.debug("Auth URL: %s...", auth_url[:100])

        # Step 2: GET the login form
        r = client.get(auth_url)
        login_url = str(r.url)

        # Step 3: Submit credentials
        form = _extract_hidden_inputs(r.text)
        form["UserName"] = username
        form["Password"] = password
        form["RememberLogin"] = "false"

        r = client.post(login_url, data=form, follow_redirects=False)
        log.debug("Login POST status: %d", r.status_code)

        if r.status_code == 200:
            raise AuthError("Login failed — check username/password")

        # Step 4: Follow redirects to the OIDC callback page
        while r.status_code in (301, 302, 303, 307):
            location = r.headers["location"].replace("&amp;", "&")
            if location.startswith("/"):
                location = AUTH_BASE + location
            log.debug("Redirect -> %s...", location[:100])
            r = client.get(location, follow_redirects=False)

        # Step 5: Extract access_token from the callback form
        callback_form = _extract_hidden_inputs(r.text)
        if "access_token" in callback_form:
            log.debug("Got access_token!")
            return callback_form["access_token"]

        raise AuthError("Could not extract access_token from login flow")


class AuthError(Exception):
    pass


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def fetch_deliveries(token: str, api_key: str) -> list[dict]:
    """Fetch open deliveries from the event log API."""
    resp = httpx.get(
        DELIVERIES_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "X-API-Key": api_key,
            "Accept": "application/json; odata.metadata=minimal; odata.streaming=true",
            "Origin": "https://www.buildinglink.com",
            "Referer": "https://www.buildinglink.com/",
        },
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def format_deliveries(raw: list[dict]) -> list[dict]:
    """Normalize raw API response into clean delivery objects."""
    items = []
    for d in raw:
        opened = d.get("openUtc", "")
        if opened:
            dt = datetime.fromisoformat(opened.rstrip("Z")).replace(tzinfo=timezone.utc)
            opened = dt.isoformat()
        items.append({
            "type": d.get("eventTypeName", "Unknown"),
            "comment": d.get("openComment", ""),
            "received_utc": opened,
            "id": d.get("id", ""),
        })
    return items


# ---------------------------------------------------------------------------
# MQTT / Home Assistant
# ---------------------------------------------------------------------------

def publish_mqtt(
    deliveries: list[dict],
    *,
    broker: str,
    port: int = 1883,
    username: str | None = None,
    password: str | None = None,
    topic_prefix: str = "buildinglink",
) -> None:
    """Publish delivery data to MQTT with HA auto-discovery."""
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if username:
        client.username_pw_set(username, password)
    client.connect(broker, port)

    # HA MQTT discovery config
    discovery_topic = f"homeassistant/sensor/{topic_prefix}_deliveries/config"
    state_topic = f"{topic_prefix}/deliveries/state"
    json_attr_topic = f"{topic_prefix}/deliveries/attributes"

    discovery_payload = {
        "name": "BuildingLink Deliveries",
        "unique_id": "buildinglink_deliveries",
        "state_topic": state_topic,
        "json_attributes_topic": json_attr_topic,
        "icon": "mdi:package-variant",
        "unit_of_measurement": "package(s)",
        "value_template": "{{ value }}",
    }

    count = len(deliveries)
    attributes = {"deliveries": deliveries}

    client.publish(discovery_topic, json.dumps(discovery_payload), retain=True)
    client.publish(state_topic, str(count), retain=True)
    client.publish(json_attr_topic, json.dumps(attributes), retain=True)
    client.disconnect()

    log.info("Published %d deliveries to MQTT", count)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _get_env(name: str) -> str:
    val = os.environ.get(name, "")
    if not val:
        print(f"Error: {name} environment variable is required", file=sys.stderr)
        sys.exit(1)
    return val


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="BuildingLink delivery checker")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    parser.add_argument("--mqtt", action="store_true", help="Publish to MQTT")
    parser.add_argument("--mqtt-broker", default=os.environ.get("MQTT_BROKER", "localhost"))
    parser.add_argument("--mqtt-port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    parser.add_argument("--mqtt-username", default=os.environ.get("MQTT_USERNAME"))
    parser.add_argument("--mqtt-password", default=os.environ.get("MQTT_PASSWORD"))
    parser.add_argument("--mqtt-topic-prefix", default=os.environ.get("MQTT_TOPIC_PREFIX", "buildinglink"))
    parser.add_argument("--interval", type=int, default=0, help="Poll interval in seconds (0 = run once)")
    parser.add_argument("--web", action="store_true", help="Serve web UI")
    parser.add_argument("--web-port", type=int, default=int(os.environ.get("WEB_PORT", "8099")))
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    # Silence noisy HTTP-level debug logs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    username = _get_env("BUILDINGLINK_USERNAME")
    password = _get_env("BUILDINGLINK_PASSWORD")
    api_key = _get_env("BUILDINGLINK_API_KEY")

    if args.web:
        from web import start_server, update_state
        threading.Thread(target=start_server, args=(args.web_port,), daemon=True).start()

    while True:
        try:
            token = authenticate(username, password)
            raw = fetch_deliveries(token, api_key)
            deliveries = format_deliveries(raw)

            if args.mqtt:
                publish_mqtt(
                    deliveries,
                    broker=args.mqtt_broker,
                    port=args.mqtt_port,
                    username=args.mqtt_username,
                    password=args.mqtt_password,
                    topic_prefix=args.mqtt_topic_prefix,
                )

            if args.web:
                update_state(deliveries)

            # Always print JSON to stdout
            output = {"count": len(deliveries), "deliveries": deliveries}
            print(json.dumps(output))

        except Exception as e:
            log.error("Failed: %s", e)
            if args.web:
                from web import update_state
                update_state([], error=str(e))
            if not args.interval:
                print(json.dumps({"count": -1, "error": str(e), "deliveries": []}))
                sys.exit(1)

        if not args.interval:
            break

        log.info("Sleeping %ds...", args.interval)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
