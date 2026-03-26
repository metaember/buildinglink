# buildinglink

Fetch pending deliveries from [BuildingLink](https://www.buildinglink.com) and optionally publish to MQTT for Home Assistant auto-discovery.

## How it works

BuildingLink doesn't offer a public API for residents. This tool authenticates via the same OIDC web login flow as the browser, then hits the internal REST API to fetch open deliveries. No scraping — it uses the same JSON endpoint the web app does.

## Setup

```bash
git clone https://github.com/metaember/buildinglink.git
cd buildinglink
cp .env.example .env
# Edit .env with your credentials
```

### Environment variables

| Variable | Required | Description |
|---|---|---|
| `BUILDINGLINK_USERNAME` | Yes | Your BuildingLink username |
| `BUILDINGLINK_PASSWORD` | Yes | Your BuildingLink password |
| `BUILDINGLINK_API_KEY` | Yes | The X-API-Key header (see below) |
| `MQTT_BROKER` | No | MQTT broker hostname (default: `localhost`) |
| `MQTT_PORT` | No | MQTT broker port (default: `1883`) |
| `MQTT_USERNAME` | No | MQTT username |
| `MQTT_PASSWORD` | No | MQTT password |
| `MQTT_TOPIC_PREFIX` | No | MQTT topic prefix (default: `buildinglink`) |
| `WEB_PORT` | No | Web UI port (default: `8099`) |

### Finding your API key

1. Log into [buildinglink.com](https://www.buildinglink.com) in your browser
2. Open DevTools → Network tab → filter by "Fetch/XHR"
3. Navigate to the Deliveries page
4. Look for requests to `eventlog-us1.buildinglink.com` and copy the `X-API-Key` header value

## Usage

### Just fetch deliveries (JSON output)

```bash
uv run buildinglink
```

```json
{
  "count": 2,
  "deliveries": [
    {
      "type": "FedEx- Box",
      "comment": "9631091350209587964900499165222783",
      "received_utc": "2026-03-25T15:51:45.013543+00:00",
      "id": "68154f88-f0eb-4c48-8cd3-407b4ecba5de"
    }
  ]
}
```

### Publish to MQTT (Home Assistant)

```bash
uv run buildinglink --mqtt --mqtt-broker 192.168.1.x
```

This publishes an auto-discovery config to MQTT. Home Assistant will automatically create a `sensor.buildinglink_deliveries` entity with the delivery count as state and full delivery details as attributes.

### Web UI

```bash
uv run buildinglink --web --interval 900
```

Serves a minimal status page at `http://localhost:8099` with a dark theme, color-coded delivery count, and auto-refresh. Also exposes a JSON API at `/api/deliveries`.

### Run on a loop (Docker)

```bash
uv run buildinglink --mqtt --interval 900
```

Polls every 900 seconds (15 minutes).

### Docker

```bash
docker build -t buildinglink .
docker run --env-file .env -p 8099:8099 buildinglink --mqtt --web --mqtt-broker 192.168.1.x --interval 900
```

Or with docker-compose:

```yaml
services:
  buildinglink:
    build: .
    env_file: .env
    ports:
      - "8099:8099"
    command: ["--mqtt", "--web", "--mqtt-broker", "mosquitto", "--interval", "900"]
    restart: unless-stopped
```

## Home Assistant

Once running with `--mqtt`, a sensor appears automatically via MQTT discovery:

- **Entity**: `sensor.buildinglink_deliveries`
- **State**: number of pending deliveries
- **Attributes**: full delivery details (type, comment, timestamp, ID)

Example automation:

```yaml
automation:
  - alias: "Notify on new delivery"
    trigger:
      - platform: state
        entity_id: sensor.buildinglink_deliveries
    condition:
      - condition: numeric_state
        entity_id: sensor.buildinglink_deliveries
        above: 0
    action:
      - service: notify.mobile_app_your_phone
        data:
          title: "Package arrived"
          message: >
            {{ state_attr('sensor.buildinglink_deliveries', 'deliveries') | map(attribute='type') | join(', ') }}
```

## Notes

- The `eventlog-us1` subdomain may vary by region. If you're not in the US, check the network requests for your building's subdomain.
- Tokens are fetched fresh on each poll — there's no persistent session to expire.
- BuildingLink may rate-limit aggressive polling. 15-minute intervals are recommended.
