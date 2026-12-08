FNN_NAMESPACE_ALIASES = {
    "http://vde.com/fnn/stb/settings/1.4.0": (
        "Bekannter Namespace im Prolan-Muster; die bereitgestellte XSD hat "
        "keinen targetNamespace."
    ),
}

# Keys are exact (XPath, lxml error type, message) triples; unrelated errors remain visible.
IGNORED_FNN_XSD_ISSUES = {
    (
        "/fnn/settings",
        "SCHEMAV_CVC_COMPLEX_TYPE_3_2_1",
        "Element 'settings', attribute 'id': The attribute 'id' is not allowed.",
    ): "Das id-Attribut kommt in den vorhandenen Hersteller-Mustern vor.",
    (
        "/fnn/settings/vendorSpecific/networkExtensions",
        "SCHEMAV_CVC_ELT_1",
        "Element 'networkExtensions': No matching global element declaration "
        "available, but demanded by the strict wildcard.",
    ): "Swistec-spezifische Erweiterung, die in der bereitgestellten XSD nicht definiert ist.",
    (
        "/fnn",
        "SCHEMAV_ELEMENT_CONTENT",
        "Element 'fnn': Missing child element(s). Expected is "
        "( {http://www.w3.org/2000/09/xmldsig#}Signature ).",
    ): "Das Theben-Muster enthält keine Signatur, obwohl die XSD eine verlangt.",
}
