"""Starting points offered by Settings > Connectors. All are editable."""

_ADB = "adb -s {ip}:5555 shell "

TEMPLATES: dict[str, dict] = {
    "Custom (describe it yourself)": {
        "name": "My device",
        "instructions": (
            "Write in your own words how to control it. Example: My desk lamp is at 192.168.1.40. "
            "To turn it on run: curl.exe http://192.168.1.40/on   To turn it off use /off."
        ),
    },
    "Android TV (adb)": {
        "name": "Android TV",
        "instructions": (
            "Controls my Android TV over the network. Run 'connect' first if an action says the device is offline or not found. "
            "Useful key codes: 3 home, 4 back, 19 up, 20 down, 21 left, 22 right, 23 select, 24 volume up, 25 volume down, "
            "164 mute, 26 power, 85 play/pause. Common packages: com.google.android.youtube.tv, com.netflix.ninja."
        ),
        "settings": {"ip": ""},
        "actions": {
            "connect": {"description": "Connect to the TV", "command": "adb connect {ip}:5555"},
            "key": {"description": "Press a remote key, given by its key code", "command": _ADB + "input keyevent {code}"},
            "open_app": {"description": "Open an app by package name", "command": _ADB + "monkey -p {package} -c android.intent.category.LEANBACK_LAUNCHER 1"},
            "type": {"description": "Type text into the focused field", "command": _ADB + "input text \"{text}\"", "space": "%s"},
        },
    },
    "LED strip (WLED)": {
        "name": "Room LED",
        "instructions": "My room LED strip, running WLED. Brightness goes from 1 to 255. Colors are red, green, blue from 0 to 255.",
        "settings": {"ip": ""},
        "actions": {
            "on": {"description": "Turn on", "http": {"method": "POST", "url": "http://{ip}/json/state", "body": "{\"on\": true}"}},
            "off": {"description": "Turn off", "http": {"method": "POST", "url": "http://{ip}/json/state", "body": "{\"on\": false}"}},
            "brightness": {"description": "Set brightness", "http": {"method": "POST", "url": "http://{ip}/json/state", "body": "{\"on\": true, \"bri\": {level}}"}},
            "color": {"description": "Set color", "http": {"method": "POST", "url": "http://{ip}/json/state", "body": "{\"on\": true, \"seg\": [{\"col\": [[{red}, {green}, {blue}]]}]}"}},
        },
    },
    "Home Assistant": {
        "name": "Home Assistant",
        "instructions": (
            "Controls my smart home through Home Assistant. Entity ids look like light.bedroom or switch.fan. "
            "Use 'states' to find the right one. Add the names of your own devices here."
        ),
        "settings": {"url": "http://homeassistant.local:8123", "token": ""},
        "actions": {
            "states": {"description": "Read one entity", "http": {"method": "GET", "url": "{url}/api/states/{entity_id}", "headers": {"Authorization": "Bearer {token}"}}},
            "service": {
                "description": "Call a service, for example domain light and service turn_on",
                "http": {
                    "method": "POST", "url": "{url}/api/services/{domain}/{service}",
                    "headers": {"Authorization": "Bearer {token}", "Content-Type": "application/json"},
                    "body": "{\"entity_id\": \"{entity_id}\"}",
                },
            },
        },
    },
    "Google Calendar": {
        "name": "Google Calendar",
        "type": "calendar",
        "instructions": (
            "In Google Calendar on a computer: Settings, click your calendar, Integrate calendar, "
            "copy 'Secret address in iCal format' and paste it above. Keep it private."
        ),
        "settings": {"secret_address": ""},
    },
    "Gmail": {
        "name": "Gmail",
        "type": "gmail",
        "instructions": "Needs 2-Step Verification on your Google account and an app password from myaccount.google.com/apppasswords.",
        "settings": {"email": "", "app_password": ""},
    },
}
