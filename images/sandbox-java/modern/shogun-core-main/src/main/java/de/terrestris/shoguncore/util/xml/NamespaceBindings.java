package de.terrestris.shoguncore.util.xml;

import javax.xml.namespace.NamespaceContext;
import java.util.Collections;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;

/** r8 modernisation: minimal stand-in for org.deegree.commons.xml.NamespaceBindings (deegree dropped). */
public class NamespaceBindings implements NamespaceContext {
    private final Map<String, String> prefixToNs = new HashMap<>();
    private final Map<String, String> nsToPrefix = new HashMap<>();

    public NamespaceBindings addNamespace(String prefix, String namespace) {
        prefixToNs.put(prefix, namespace);
        nsToPrefix.put(namespace, prefix);
        return this;
    }

    @Override
    public String getNamespaceURI(String prefix) {
        return prefixToNs.get(prefix);
    }

    @Override
    public String getPrefix(String namespaceURI) {
        return nsToPrefix.get(namespaceURI);
    }

    @Override
    public Iterator<String> getPrefixes(String namespaceURI) {
        String p = nsToPrefix.get(namespaceURI);
        return p == null ? Collections.<String>emptyIterator() : Collections.singletonList(p).iterator();
    }
}
