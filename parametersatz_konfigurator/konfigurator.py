from __future__ import annotations

import ipaddress
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from src.konfigurator_config import (
    EXPECTED_CONNECTION_TIMEOUT,
    EXPECTED_DEFAULT_RELAY_ATTRIBUTES,
    EXPECTED_IPV4,
    EXPECTED_IPV6,
    EXPECTED_NTP_ATTRIBUTES,
    EXPECTED_RESERVE_ATTRIBUTES,
    EXPECTED_UPDATE_ATTRIBUTES,
    MANUFACTURERS,
)
from src.fnn_validator import (
    local_name,
    parse_xml_content,
    required_element_issues,
    validate_fnn_xsd_content,
    validate_xml_content,
)
from src.konfigurator_ui import launch_gui

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "Angepasste_Parametersätze"


@dataclass(frozen=True)
class Change:
    title: str
    before: str
    after: str


@dataclass(frozen=True)
class TransformResult:
    xml: bytes
    changes: list[Change]
    warnings: list[str]
    has_signature: bool


@dataclass(frozen=True)
class ProcessResult:
    output_path: Path
    changes: list[Change]
    warnings: list[str]
    source_xsd_issues: list[str]
    output_xsd_issues: list[str]
    has_signature: bool


def _qualified_name(parent: ET.Element, name: str) -> str:
    if parent.tag.startswith("{"):
        namespace = parent.tag.split("}", 1)[0][1:]
        return f"{{{namespace}}}{name}"
    return name


def _serialize_element(element: ET.Element) -> str:
    tail = element.tail
    element.tail = None
    try:
        return ET.tostring(element, encoding="unicode", short_empty_elements=True)
    finally:
        element.tail = tail


def identify_manufacturer(stb_id: str) -> tuple[str, str]:
    match = re.fullmatch(r"G(PLN|SWIC|THE)([A-Za-z0-9._-]+)", stb_id.strip(), re.IGNORECASE)
    if match is None:
        raise ValueError(
            "Die STB-ID muss mit GPLN, GSWIC oder GTHE beginnen "
            "und danach eine Geräte-ID enthalten."
        )
    return MANUFACTURERS[match.group(1).upper()]


def _set_attributes(element: ET.Element, attributes: dict[str, str]) -> None:
    element.attrib.clear()
    element.attrib.update(attributes)


def _record_change(
    changes: list[Change],
    title: str,
    element: ET.Element,
    update: Callable[[], None],
) -> None:
    before = _serialize_element(element)
    update()
    after = _serialize_element(element)
    if before != after:
        changes.append(Change(title, before, after))


def _set_empty_element(
    element: ET.Element, attributes: dict[str, str]
) -> None:
    tail = element.tail
    element.attrib.clear()
    element.text = None
    element[:] = []
    element.attrib.update(attributes)
    element.tail = tail


def _insert_after(parent: ET.Element, previous: ET.Element, name: str) -> ET.Element:
    index = list(parent).index(previous)
    tail = previous.tail or "\n      "
    previous.tail = tail
    element = ET.Element(_qualified_name(parent, name))
    element.tail = tail
    parent.insert(index + 1, element)
    return element


def _register_namespaces(declarations: list[tuple[str, str]]) -> None:
    default_uri = next((uri for prefix, uri in declarations if not prefix), None)
    preferred_prefixes: dict[str, str] = {}
    used_prefixes: set[str] = set()

    for prefix, uri in declarations:
        if (
            prefix
            and uri != default_uri
            and not re.fullmatch(r"ns\d+", prefix)
            and prefix not in used_prefixes
        ):
            preferred_prefixes[uri] = prefix
            used_prefixes.add(prefix)

    for _, uri in declarations:
        if uri == default_uri or uri in preferred_prefixes:
            continue
        prefix = "ds" if "ds" not in used_prefixes else "namespace"
        suffix = 1
        while prefix in used_prefixes:
            prefix = f"namespace{suffix}"
            suffix += 1
        preferred_prefixes[uri] = prefix
        used_prefixes.add(prefix)

    for uri, prefix in preferred_prefixes.items():
        ET.register_namespace(prefix, uri)
    if default_uri is not None:
        ET.register_namespace("", default_uri)


def _ensure_stb_settings(stb: ET.Element, changes: list[Change]) -> None:
    ntp_profiles = [
        element for element in list(stb) if local_name(element) == "commProfileNtp"
    ]
    if not ntp_profiles:
        raise ValueError("Im <stb>-Bereich fehlt das erforderliche <commProfileNtp>-Element.")
    for index, profile in enumerate(ntp_profiles, start=1):
        _record_change(
            changes,
            f"<commProfileNtp> #{index}",
            profile,
            lambda profile=profile: _set_attributes(profile, EXPECTED_NTP_ATTRIBUTES),
        )

    relay_settings = [
        element for element in list(stb) if local_name(element) == "relayDefaultSetting"
    ]
    updates = [element for element in list(stb) if local_name(element) == "update"]
    anchor = ntp_profiles[-1]

    if not relay_settings:
        relay_settings = [_insert_after(stb, anchor, "relayDefaultSetting")]
        changes.append(
            Change(
                "Fehlendes <relayDefaultSetting> ergänzt",
                "(nicht vorhanden)",
                _serialize_element(relay_settings[0]),
            )
        )
    if not updates:
        anchor = relay_settings[-1]
        updates = [_insert_after(stb, anchor, "update")]
        changes.append(
            Change("Fehlendes <update> ergänzt", "(nicht vorhanden)", _serialize_element(updates[0]))
        )

    if list(stb).index(relay_settings[0]) > list(stb).index(updates[0]):
        relay = relay_settings[0]
        update = updates[0]
        before = f"{_serialize_element(update)}\n{_serialize_element(relay)}"
        stb.remove(relay)
        stb.insert(list(stb).index(update), relay)
        changes.append(
            Change(
                "<relayDefaultSetting> vor <update> sortiert",
                before,
                f"{_serialize_element(relay)}\n{_serialize_element(update)}",
            )
        )

    for index, element in enumerate(relay_settings, start=1):
        _record_change(
            changes,
            f"<relayDefaultSetting> #{index}",
            element,
            lambda element=element: _set_empty_element(
                element, EXPECTED_DEFAULT_RELAY_ATTRIBUTES
            ),
        )
    for index, element in enumerate(updates, start=1):
        _record_change(
            changes,
            f"<update> #{index}",
            element,
            lambda element=element: _set_empty_element(element, EXPECTED_UPDATE_ATTRIBUTES),
        )


def _check_load_balancer_addresses(stb: ET.Element) -> list[str]:
    warnings: list[str] = []
    emt_addresses = [
        element
        for element in stb.iter()
        if local_name(element) == "hks3EmtAddress"
    ]
    if not emt_addresses:
        return [
            "Im <stb>-Bereich wurde kein <hks3EmtAddress>-Element gefunden; "
            "die Load-Balancer-Adresse konnte nicht geprüft werden."
        ]

    found_address = False
    for emt_address in emt_addresses:
        for address_name, expected in (
            ("ipv4Address", EXPECTED_IPV4),
            ("ipv6Address", EXPECTED_IPV6),
        ):
            for element in emt_address.iter():
                if local_name(element) != address_name:
                    continue
                found_address = True
                value = (element.text or "").strip()
                try:
                    actual = ipaddress.ip_address(value)
                except ValueError:
                    actual = None
                if actual != expected:
                    family = "IPv4" if address_name == "ipv4Address" else "IPv6"
                    warnings.append(
                        f"Die {family}-Adresse in <hks3EmtAddress> ist "
                        f"'{value or '(leer)'}'; erwartet wird '{expected}' "
                        "für den aktiven Load Balancer."
                    )
    if not found_address:
        warnings.append(
            "In den <hks3EmtAddress>-Elementen wurde keine IPv4- oder IPv6-Adresse gefunden."
        )
    return warnings


def _sort_relay_thresholds(cls_elements: list[ET.Element], changes: list[Change]) -> None:
    for cls_index, cls in enumerate(cls_elements, start=1):
        binary_codings = [
            element for element in cls.iter() if local_name(element) == "binaryCoding"
        ]
        for coding_index, coding in enumerate(binary_codings, start=1):
            children = list(coding)
            relays = [child for child in children if local_name(child) == "levelCoding"]
            if len(relays) < 2:
                continue
            try:
                thresholds = [
                    Decimal(relay.attrib["powerThreshold"]) for relay in relays
                ]
                if not all(threshold.is_finite() for threshold in thresholds):
                    raise InvalidOperation
                ordered = [
                    relay
                    for _, relay in sorted(
                        zip(thresholds, relays),
                        key=lambda item: abs(item[0]),
                        reverse=True,
                    )
                ]
            except (KeyError, InvalidOperation) as error:
                raise ValueError(
                    f"Ein <levelCoding>-Element in <cls> #{cls_index} hat "
                    "keinen gültigen numerischen powerThreshold."
                ) from error

            if relays == ordered:
                continue
            changed_positions = [
                (
                    position,
                    _serialize_element(before_relay),
                    _serialize_element(after_relay),
                )
                for position, (before_relay, after_relay) in enumerate(
                    zip(relays, ordered), start=1
                )
                if before_relay is not after_relay
            ]
            destination_tails = [
                child.tail for child in children if local_name(child) == "levelCoding"
            ]
            replacements = iter(zip(ordered, destination_tails))
            reordered_children: list[ET.Element] = []
            for child in children:
                if local_name(child) == "levelCoding":
                    replacement, tail = next(replacements)
                    replacement.tail = tail
                    reordered_children.append(replacement)
                else:
                    reordered_children.append(child)
            coding[:] = reordered_children
            for position, before, after in changed_positions:
                changes.append(
                    Change(
                        f"Relais-Schwellwert in <cls> #{cls_index}, "
                        f"<binaryCoding> #{coding_index}, Position #{position} sortiert",
                        before,
                        after,
                    )
                )


def _update_cls_settings(cls_elements: list[ET.Element], changes: list[Change]) -> None:
    for cls_index, cls in enumerate(cls_elements, start=1):
        reserves = [element for element in cls.iter() if local_name(element) == "reserve"]
        if not reserves:
            raise ValueError(f"Im <cls>-Bereich #{cls_index} fehlt das erforderliche <reserve>.")
        for reserve_index, reserve in enumerate(reserves, start=1):
            _record_change(
                changes,
                f"<reserve> in <cls> #{cls_index}, Element #{reserve_index}",
                reserve,
                lambda reserve=reserve: _set_attributes(reserve, EXPECTED_RESERVE_ATTRIBUTES),
            )

        timeouts = [
            element for element in list(cls) if local_name(element) == "connectionTimeout"
        ]
        if not timeouts:
            raise ValueError(
                f"Im <cls>-Bereich #{cls_index} fehlt das erforderliche <connectionTimeout>."
            )
        for timeout_index, timeout in enumerate(timeouts, start=1):
            def set_timeout(timeout: ET.Element = timeout) -> None:
                timeout.text = EXPECTED_CONNECTION_TIMEOUT
                timeout[:] = []

            _record_change(
                changes,
                f"<connectionTimeout> in <cls> #{cls_index}, Element #{timeout_index}",
                timeout,
                set_timeout,
            )


def _extract_doctype(xml_content: bytes) -> bytes | None:
    start = xml_content.find(b"<!DOCTYPE")
    if start < 0:
        return None

    quote: int | None = None
    bracket_depth = 0
    for index in range(start + len(b"<!DOCTYPE"), len(xml_content)):
        character = xml_content[index]
        if quote is not None:
            if character == quote:
                quote = None
            continue
        if character in (ord('"'), ord("'")):
            quote = character
        elif character == ord("["):
            bracket_depth += 1
        elif character == ord("]"):
            bracket_depth = max(0, bracket_depth - 1)
        elif character == ord(">") and bracket_depth == 0:
            return xml_content[start : index + 1]
    return None


def transform_xml(xml_content: bytes) -> TransformResult:
    root, namespaces = parse_xml_content(xml_content)
    _register_namespaces(namespaces)
    required_issues = required_element_issues(root)
    if required_issues:
        raise ValueError("\n".join(required_issues))
    settings = next(
        element for element in list(root) if local_name(element) == "settings"
    )
    stb = next(element for element in list(settings) if local_name(element) == "stb")
    cls_elements = [element for element in list(settings) if local_name(element) == "cls"]

    changes: list[Change] = []
    warnings = _check_load_balancer_addresses(stb)
    _ensure_stb_settings(stb, changes)
    _sort_relay_thresholds(cls_elements, changes)
    _update_cls_settings(cls_elements, changes)
    ET.indent(root, space="  ")

    doctype = _extract_doctype(xml_content)
    output = ET.tostring(
        root,
        encoding="utf-8",
        xml_declaration=True,
        short_empty_elements=True,
    )
    if doctype is not None:
        declaration_end = output.find(b"?>")
        if declaration_end >= 0:
            insertion_point = declaration_end + 2
            output = output[:insertion_point] + b"\n" + doctype + output[insertion_point:]

    return TransformResult(
        xml=output,
        changes=changes,
        warnings=warnings,
        has_signature=any(local_name(element) == "Signature" for element in root.iter()),
    )


def process_file(
    source_path: Path, stb_id: str, *, overwrite: bool = False
) -> ProcessResult:
    _, manufacturer_slug = identify_manufacturer(stb_id)
    source_path = source_path.expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"Die XML-Datei wurde nicht gefunden: {source_path}")
    if source_path.suffix.lower() != ".xml":
        raise ValueError("Bitte eine Datei mit der Endung .xml auswählen.")

    output_path = OUTPUT_DIR / f"config_{manufacturer_slug}_{stb_id.strip()}.xml"
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"Zieldatei existiert bereits: {output_path}")
    source_xml = source_path.read_bytes()
    transformed = transform_xml(source_xml)
    source_xsd_issues = validate_fnn_xsd_content(source_xml)
    output_validation = validate_xml_content(transformed.xml)
    if output_validation.syntax_issues or output_validation.required_element_issues:
        raise ValueError(
            "Die erzeugte XML-Datei ist strukturell ungültig:\n"
            + "\n".join(
                output_validation.syntax_issues
                + output_validation.required_element_issues
            )
        )
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(transformed.xml)
    return ProcessResult(
        output_path=output_path,
        changes=transformed.changes,
        warnings=transformed.warnings,
        source_xsd_issues=source_xsd_issues,
        output_xsd_issues=output_validation.xsd_issues,
        has_signature=transformed.has_signature,
    )




if __name__ == "__main__":
    launch_gui(process_file)