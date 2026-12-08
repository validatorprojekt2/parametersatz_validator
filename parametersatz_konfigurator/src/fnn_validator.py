from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from lxml import etree

from .konfigurator_config import FNN_XSD_PATH
from .fnn_validation_exceptions import (
    FNN_NAMESPACE_ALIASES,
    IGNORED_FNN_XSD_ISSUES,
)


class FnnSchemaError(RuntimeError):
    pass


class FnnXmlSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class ValidationResult:
    syntax_issues: list[str]
    required_element_issues: list[str]
    xsd_issues: list[str]

    @property
    def is_valid(self) -> bool:
        return not (
            self.syntax_issues or self.required_element_issues or self.xsd_issues
        )


class NamespaceTrackingTreeBuilder(ET.TreeBuilder):
    def __init__(self) -> None:
        super().__init__(insert_comments=True, insert_pis=True)
        self.namespaces: list[tuple[str, str]] = []

    def start_ns(self, prefix: str, uri: str) -> None:
        self.namespaces.append((prefix, uri))


def parse_xml_content(xml_content: bytes) -> tuple[ET.Element, list[tuple[str, str]]]:
    builder = NamespaceTrackingTreeBuilder()
    xml_parser = ET.XMLParser(target=builder)
    xml_parser.feed(xml_content)
    return xml_parser.close(), builder.namespaces


def local_name(element: ET.Element) -> str:
    if not isinstance(element.tag, str):
        return ""
    return element.tag.rsplit("}", 1)[-1]


def required_element_issues(root: ET.Element) -> list[str]:
    issues: list[str] = []
    if local_name(root) != "fnn":
        issues.append("Das Wurzelelement muss <fnn> sein.")

    settings_elements = [
        element for element in list(root) if local_name(element) == "settings"
    ]
    if len(settings_elements) != 1:
        issues.append("Das Wurzelelement muss genau ein direktes <settings>-Element enthalten.")
        return issues

    settings = settings_elements[0]
    stb_elements = [element for element in list(settings) if local_name(element) == "stb"]
    cls_elements = [element for element in list(settings) if local_name(element) == "cls"]
    if len(stb_elements) != 1:
        issues.append("<settings> muss genau ein <stb>-Element enthalten.")
    if not cls_elements:
        issues.append("<settings> muss mindestens ein <cls>-Element enthalten.")
    elif len(cls_elements) > 4:
        issues.append("<settings> darf höchstens vier <cls>-Elemente enthalten.")

    if stb_elements:
        ntp_profiles = [
            element for element in list(stb_elements[0])
            if local_name(element) == "commProfileNtp"
        ]
        if len(ntp_profiles) != 1:
            issues.append("<stb> muss genau ein <commProfileNtp>-Element enthalten.")

    for index, cls in enumerate(cls_elements, start=1):
        reserves = [element for element in cls.iter() if local_name(element) == "reserve"]
        if not reserves:
            issues.append(f"<cls> #{index} muss mindestens ein <reserve>-Element enthalten.")
        timeouts = [
            element for element in list(cls) if local_name(element) == "connectionTimeout"
        ]
        if len(timeouts) != 1:
            issues.append(
                f"<cls> #{index} muss genau ein direktes <connectionTimeout>-Element enthalten."
            )
    return issues


@lru_cache(maxsize=1)
def _load_fnn_schema() -> etree.XMLSchema:
    if not FNN_XSD_PATH.is_file():
        raise FnnSchemaError(f"FNN-XSD-Datei nicht gefunden: {FNN_XSD_PATH}")
    try:
        parser = etree.XMLParser(
            load_dtd=False,
            no_network=True,
            resolve_entities=True,
        )
        schema_document = etree.parse(str(FNN_XSD_PATH), parser)
        return etree.XMLSchema(schema_document)
    except etree.LxmlError as error:
        raise FnnSchemaError(f"FNN-XSD konnte nicht geladen werden: {error}") from error


def _normalize_known_fnn_namespace(document: etree._Element) -> None:
    for element in document.iter():
        if not isinstance(element.tag, str):
            continue
        qualified_name = etree.QName(element)
        if qualified_name.namespace in FNN_NAMESPACE_ALIASES:
            element.tag = qualified_name.localname


def validate_fnn_xsd_content(xml_content: bytes) -> list[str]:
    parser = etree.XMLParser(
        load_dtd=False,
        no_network=True,
        resolve_entities=False,
    )
    try:
        document = etree.fromstring(xml_content, parser)
    except etree.XMLSyntaxError as error:
        raise FnnXmlSyntaxError(f"XML-Syntaxfehler: {error}") from error

    _normalize_known_fnn_namespace(document)
    schema = _load_fnn_schema()
    if schema.validate(document):
        return []

    issues: list[str] = []
    for issue in schema.error_log:
        exception_key = (issue.path, issue.type_name, issue.message)
        if exception_key in IGNORED_FNN_XSD_ISSUES:
            continue
        issues.append(f"Zeile {issue.line}: {issue.message}")
    return issues


def validate_xml_content(xml_content: bytes) -> ValidationResult:
    try:
        root, _ = parse_xml_content(xml_content)
    except ET.ParseError as error:
        return ValidationResult(
            syntax_issues=[str(error)],
            required_element_issues=[],
            xsd_issues=[],
        )

    required_issues = required_element_issues(root)
    try:
        xsd_issues = validate_fnn_xsd_content(xml_content)
    except FnnXmlSyntaxError as error:
        return ValidationResult(
            syntax_issues=[str(error)],
            required_element_issues=required_issues,
            xsd_issues=[],
        )
    return ValidationResult(
        syntax_issues=[],
        required_element_issues=required_issues,
        xsd_issues=xsd_issues,
    )


def validate_xml_file(path: Path) -> ValidationResult:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Die XML-Datei wurde nicht gefunden: {path}")
    if path.suffix.lower() != ".xml":
        raise ValueError("Bitte eine Datei mit der Endung .xml auswählen.")
    return validate_xml_content(path.read_bytes())
