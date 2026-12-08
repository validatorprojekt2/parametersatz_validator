import ipaddress
from pathlib import Path


COLORS = {
    "navy": "#002D5B",
    "navy_light": "#174A73",
    "orange": "#F36C21",
    "orange_button": "#B84A00",
    "orange_hover": "#963C00",
    "background": "#F2F5F8",
    "surface": "#FFFFFF",
    "text": "#172B3F",
    "muted": "#617589",
    "border": "#D7E0E8",
    "success": "#18734B",
    "warning": "#8A4B08",
    "change_before": "#B42318",
}

EXPECTED_IPV4 = ipaddress.ip_address("10.107.101.11")
EXPECTED_IPV6 = ipaddress.ip_address("2a0b:f400:100:156::a:1")
MANUFACTURERS = {
    "PLN": ("Prolan", "prolan"),
    "SWIC": ("Swistec", "swistec"),
    "THE": ("Theben", "theben"),
}
EXPECTED_NTP_ATTRIBUTES = {"mode": "hks3-socks", "syncCycleTime": "3600"}
EXPECTED_DEFAULT_RELAY_ATTRIBUTES = {
    "s1": "off",
    "s2": "off",
    "w3": "off",
    "w4": "off",
}
EXPECTED_UPDATE_ATTRIBUTES = {"fallbackTime": "86400"}
EXPECTED_RESERVE_ATTRIBUTES = {"interval": "3600", "occPer": "Hour"}
EXPECTED_CONNECTION_TIMEOUT = "3600"
FNN_XSD_PATH = (
    Path(__file__).resolve().parent.parent
    / "resources"
    / "fnn-steuerbox-settings-v1.4.0.xsd"
)
