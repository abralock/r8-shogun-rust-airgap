package de.terrestris.shoguncore.util.xml;

/** r8 modernisation: the subset of org.deegree.commons.xml.CommonNamespaces (3.4.11) that shogun-core uses. */
public final class CommonNamespaces {
    public static final String OWS_NS = "http://www.opengis.net/ows";
    public static final String OWS_11_NS = "http://www.opengis.net/ows/1.1";
    private static final NamespaceBindings NS = new NamespaceBindings();

    static {
        NS.addNamespace("iso19115brief", "http://schemas.opengis.net/iso19115brief");
        NS.addNamespace("crs", "http://www.deegree.org/crs");
        NS.addNamespace("gml", "http://www.opengis.net/gml");
        NS.addNamespace("ogc", "http://www.opengis.net/ogc");
        NS.addNamespace("xsi", "http://www.w3.org/2001/XMLSchema-instance");
        NS.addNamespace("gco", "http://www.isotc211.org/2005/gco");
        NS.addNamespace("se", "http://www.opengis.net/se");
        NS.addNamespace("iso19119", "http://schemas.opengis.net/iso19119");
        NS.addNamespace("gml3_2", "http://www.opengis.net/gml/3.2");
        NS.addNamespace("xml", "http://www.w3.org/XML/1998/namespace");
        NS.addNamespace("iso19115", "http://schemas.opengis.net/iso19115full");
        NS.addNamespace("smXML", "http://metadata.dgiwg.org/smXML");
        NS.addNamespace("xs", "http://www.w3.org/2001/XMLSchema");
        NS.addNamespace("wms", "http://www.opengis.net/wms");
        NS.addNamespace("apiso", "http://www.opengis.net/cat/csw/apiso/1.0");
        NS.addNamespace("xlink", "http://www.w3.org/1999/xlink");
        NS.addNamespace("dc", "http://purl.org/dc/elements/1.1/");
        NS.addNamespace("gmd", "http://www.isotc211.org/2005/gmd");
    }

    private CommonNamespaces() {
    }

    public static NamespaceBindings getNamespaceContext() {
        return NS;
    }
}
