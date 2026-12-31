"""cFos Powerbrain http API interface."""
import requests

API_GET_VALIDATE_AUTH = "/ui/en/sim.htm"
API_GET_PARAMS = "/cnf?cmd=get_params"
API_SET_PARAMS = "/cnf?cmd=set_params"
API_GET_DEV_INFO = "/cnf?cmd=get_dev_info"
API_GET_ENTER_RFID = "/cnf?cmd=enter_rfid&rfid="
API_GET_SET_VAR = "/cnf?cmd=set_cm_vars&name="
API_OVERRIDE_DEVICE = "/cnf?cmd=override_device&dev_id="
API_OVERRIDE_FLAG_AMPS = "&mamps="
API_OVERRIDE_FLAGS = "&flags="
API_DEV_ID = "&dev_id="
API_VAR_VAL = "&val="
API_SET_METER = "/cnf?cmd=set_ajax_meter"
API_GET_DEVICES_CFG = "/cnf?cmd=get_devices"
API_SET_DEVICE_CFG = "/cnf?cmd=set_device"
API_MODBUS_EVSE = "/cnf?cmd=modbus&device=evse"

# Registers of the wallbox built into the Power Brain, see
# https://cfos-emobility.de/en/cfos-power-brain/modbus-registers.htm
REG_RELAY_SELECT = 8087  # 0 = 3-phase contactor, 1 = 1-phase contactor
STATE_NO_VEHICLE = 1  # "state" in get_dev_info: waiting, no vehicle connected


class AuthenticationError(Exception):
    """Raised when the Powerbrain rejects the admin credentials."""


class Powerbrain:
    """Powerbrain charging controller class."""

    def __init__(self, host, username, password):
        """Initialize the Powerbrain instance."""
        self.host = host
        self.username = username
        self.password = password
        self.name = ""
        self.devices = {}
        self.attributes = {}
        self.version = 0.0

    def validate_auth(self):
        """Make a request to check if given admin username and password are valid."""
        response = requests.get(
            self.host + API_GET_VALIDATE_AUTH,
            timeout=5,
            auth=(self.username, self.password),
            allow_redirects=False,
        )
        # Depending on the firmware, invalid credentials are answered with 401/403
        # or with a redirect to the login page (e.g. 302 on 2.12.13)
        if response.status_code in (401, 403) or (
            response.is_redirect and "login" in response.headers.get("Location", "")
        ):
            raise AuthenticationError
        response.raise_for_status()

    def get_devices(self):
        """Get powerbrain attributes and available devices."""

        dev_info = requests.get(self.host + API_GET_DEV_INFO, timeout=5).json()

        params = dev_info["params"]
        self.name = params["title"]
        self.attributes = params
        version_list = params["version"].split(".")
        self.version = float(version_list[0] + "." + version_list[1])

        for device_attr in dev_info["devices"]:
            if device_attr["device_enabled"]:
                if device_attr["is_evse"]:
                    self.devices[device_attr["dev_id"]] = Evse(device_attr, self)
                else:
                    self.devices[device_attr["dev_id"]] = Meter(device_attr, self)

    def update_device_status(self):
        """Update the device status."""
        dev_info = requests.get(self.host + API_GET_DEV_INFO, timeout=5).json()
        for k, device in self.devices.items():
            attr = next((x for x in dev_info["devices"] if x["dev_id"] == k), "")
            device.update_status(attr)

    def get_device_state(self, dev_id: str):
        """Read the current state of a device."""
        dev_info = requests.get(self.host + API_GET_DEV_INFO, timeout=5).json()
        return next(
            (x.get("state") for x in dev_info["devices"] if x["dev_id"] == dev_id),
            None,
        )

    def enter_rfid(self, rfid, dev=""):
        """Enter RFID or PIN code."""
        dev_id = ""
        if dev != "":
            dev_id = API_DEV_ID + dev
        requests.get(self.host + API_GET_ENTER_RFID + rfid + dev_id, timeout=5)

    def set_variable(self, name, value):
        """Set value of a charging manager variable."""
        requests.get(
            f"{self.host}{API_GET_SET_VAR}{name}{API_VAR_VAL}{value}",
            timeout=5,
            auth=(self.username, self.password),
        )

    def set_params(self, params: dict):
        """Set global Charging Manager parameters via POST.

        Supported keys include: min_pause_time, disable_policy, max_total_current,
        reserve_current, lb_enabled, feed_in_tariff, price_model, surplus_expr, etc.
        """
        response = requests.post(
            self.host + API_SET_PARAMS,
            json=params,
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()

    def get_charging_rules(self, dev_id: str) -> list:
        """Get current charging rules for a device via get_devices (full config).

        Returns list of rule dicts with cFos native format:
            ctype   (int)   condition type (0=always/time, 1=solar surplus, ...)
            atype   (int)   action type (0=set current, 10=pause)
            aexpr   (int)   action value (current in mA, or 1 for pause)
            days    (int)   weekday bitfield (bit0=Mon...bit6=Sun, 127=all)
            time    (int)   start time in minutes since midnight
            dur     (int)   duration in minutes
            udur    (int)   undercut duration in seconds
            flags   (int)   rule flags (16=normal, 18=end-on-finish)
            ena     (bool)  rule enabled
            cmt     (str)   comment/name for the rule
            id      (int)   rule id (0 = auto-assigned)
        """
        response = requests.get(
            self.host + API_GET_DEVICES_CFG,
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()
        devices_cfg = response.json()
        device = next(
            (d for d in devices_cfg if d["dev_id"] == dev_id), None
        )
        if device is None:
            raise ValueError(f"Device {dev_id} not found")
        crule_set = device.get("crule_set") or {}
        rule_set = crule_set.get("rule_set") or {}
        return rule_set.get("", [])

    def set_charging_rules(self, dev_id: str, rules: list):
        """Set charging rules for a specific device via set_device (full config).

        Reads current device config via get_devices, replaces crule_set.rule_set['']
        with the provided rules list, and POSTs to cmd=set_device.

        Each rule is a dict with cFos native format (see get_charging_rules).
        Common rule templates:

        Time-based charging rule (e.g. 22:00-07:00 at 16A every day):
            {
                'cmt': 'Overnight',
                'days': 127,
                'ctype': 0,       # 0 = no condition / time window
                'atype': 0,       # 0 = set to value (current in mA)
                'aexpr': 16000,   # 16A
                'time': 1320,     # 22:00 = 22*60
                'dur': 540,       # 9h = 540 min
                'udur': 0,
                'flags': 16,
                'ena': True,
                'id': 0,
            }

        Pause rule (e.g. pause for 5 min if solar < 3000W):
            {
                'cmt': 'Pause low solar',
                'days': 127,
                'ctype': 1,       # 1 = solar surplus condition
                'atype': 10,      # 10 = pause
                'aexpr': 1,
                'cexpr': 3000,    # threshold in W
                'udur': 300,
                'flags': 18,
                'ena': True,
                'id': 0,
            }
        """
        import json as _json
        # Fetch full device config
        response = requests.get(
            self.host + API_GET_DEVICES_CFG,
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()
        devices_cfg = response.json()
        device = next(
            (d for d in devices_cfg if d["dev_id"] == dev_id), None
        )
        if device is None:
            raise ValueError(f"Device {dev_id} not found")

        # Ensure crule_set structure exists
        if not device.get("crule_set"):
            device["crule_set"] = {"rule_set": {"": []}, "selected_id": ""}
        if "rule_set" not in device["crule_set"]:
            device["crule_set"]["rule_set"] = {"": []}
        if "" not in device["crule_set"]["rule_set"]:
            device["crule_set"]["rule_set"][""] = []

        device["crule_set"]["rule_set"][""] = rules

        # POST updated device config (UI format: '{ "devices": [<dev>]}')
        payload = '{ "devices": [' + _json.dumps(device) + ']}'
        response = requests.post(
            self.host + API_SET_DEVICE_CFG,
            data=payload,
            headers={"Content-Type": "application/json"},
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()

    def read_evse_register(self, register: int) -> int:
        """Read a Modbus register of the built-in wallbox."""
        response = requests.get(
            f"{self.host}{API_MODBUS_EVSE}&read={register}",
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()
        value = response.json()
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        # Errors are reported as a string with HTTP status 200
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Reading register {register} failed: {value}") from exc

    def write_evse_register(self, register: int, value: int):
        """Write a Modbus register of the built-in wallbox."""
        response = requests.get(
            f"{self.host}{API_MODBUS_EVSE}&write={register}&value={value}",
            timeout=5,
            auth=(self.username, self.password),
        )
        response.raise_for_status()
        # Errors are reported as a string with HTTP status 200
        answer = response.text.lower()
        if any(word in answer for word in ("unknown", "bad", "error")):
            raise ValueError(f"Writing register {register} failed: {response.text}")


class Device:
    """Device connected via Powerbrain."""

    def __init__(self, attr, brain: Powerbrain):
        """Initialize the device instance."""
        self.name = attr["name"]
        self.dev_id = attr["dev_id"]
        self.attributes = attr
        self.brain = brain

    def update_status(self, attr):
        """Update attributes."""
        self.attributes = attr


class Evse(Device):
    """EVSE device."""

    def override_current_limit(self, value: float):
        """Override max charging current."""
        response = requests.get(
            f"{self.brain.host}{API_OVERRIDE_DEVICE}{self.dev_id}{API_OVERRIDE_FLAG_AMPS}{value}",
            timeout=5,
            auth=(self.brain.username, self.brain.password),
        )
        response.raise_for_status()

    def disable_charging(self, disable: bool):
        """Disable or enable charging."""
        response = requests.get(
            f"{self.brain.host}{API_OVERRIDE_DEVICE}{self.dev_id}{API_OVERRIDE_FLAGS}{'C' if disable else 'c'}",
            timeout=5,
            auth=(self.brain.username, self.brain.password),
        )
        response.raise_for_status()

    def disable_charging_rules(self, disable: bool):
        """Disable or enable evse charging rules."""
        response = requests.get(
            f"{self.brain.host}{API_OVERRIDE_DEVICE}{self.dev_id}{API_OVERRIDE_FLAGS}{'E' if disable else 'e'}",
            timeout=5,
            auth=(self.brain.username, self.brain.password),
        )
        response.raise_for_status()

    def disable_user_rules(self, disable: bool):
        """Disable or enable user charging rules."""
        response = requests.get(
            f"{self.brain.host}{API_OVERRIDE_DEVICE}{self.dev_id}{API_OVERRIDE_FLAGS}{'U' if disable else 'u'}",
            timeout=5,
            auth=(self.brain.username, self.brain.password),
        )
        response.raise_for_status()

    def get_charging_rules(self) -> list:
        """Get current charging rules for this EVSE."""
        return self.brain.get_charging_rules(self.dev_id)

    def set_charging_rules(self, rules: list):
        """Set charging rules for this EVSE. See Powerbrain.set_charging_rules for rule format."""
        self.brain.set_charging_rules(self.dev_id, rules)

    phases = None  # selected contactor: 1 or 3, None if unknown
    phase_lock = True  # only allow switching while no vehicle is connected

    @property
    def is_internal(self) -> bool:
        """Whether this is the wallbox built into the Power Brain (address evse:)."""
        return "evse:" in self.attributes.values()

    def update_status(self, attr):
        """Update attributes and the selected contactor."""
        super().update_status(attr)
        self.update_phase_mode()

    def update_phase_mode(self):
        """Read which contactor is selected."""
        if not self.is_internal:
            return
        try:
            relay = self.brain.read_evse_register(REG_RELAY_SELECT)
        except (requests.RequestException, ValueError):
            # Older hardware has no second contactor; keep the other values working
            self.phases = None
            return
        self.phases = {0: 3, 1: 1}.get(relay)

    def set_phase_mode(self, phases: int):
        """Switch the built-in wallbox to 1 or 3 phases."""
        if phases not in (1, 3):
            raise ValueError(f"Phases must be 1 or 3, not {phases}")
        if not self.is_internal:
            raise ValueError(
                f"{self.dev_id} is not the wallbox built into the Power Brain"
            )
        self.update_phase_mode()
        if phases == self.phases:
            return
        # Ask now: the last poll may be older than the moment of plugging in
        if self.phase_lock and self.brain.get_device_state(self.dev_id) != STATE_NO_VEHICLE:
            raise ValueError(
                "Phase switching is locked while a vehicle is connected "
                "or the wallbox is not ready"
            )
        self.brain.write_evse_register(REG_RELAY_SELECT, 1 if phases == 1 else 0)
        self.phases = phases


class Meter(Device):
    """Energy meter device"""

    def set_value(self, data):
        """Send values to an HTTP input meter.

        Supported keys (see cFos HTTP API docs):
            power_va        (int)   Active power in W or VA
            import_wh       (int)   Imported energy in Wh
            export_wh       (int)   Exported energy in Wh
            voltage         (list)  [v1, v2, v3] in V
            current         (list)  [c1, c2, c3] in mA
            is_va           (bool)  True if power is in VA
            soc             (int)   State of charge 0-100% (storage meters only)
        """
        response = requests.post(
            f"{self.brain.host}{API_SET_METER}{API_DEV_ID}{self.dev_id}",
            json=data,
            timeout=5,
            auth=(self.brain.username, self.brain.password),
        )
        response.raise_for_status()


