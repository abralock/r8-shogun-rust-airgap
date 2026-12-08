package de.terrestris.shoguncore.util.data;

import java.util.LinkedHashMap;
import java.util.Map;

/**
 * r8 modernisation: replaces org.jboss.elasticsearch.tools.content.StructureUtils#putValueIntoMapOfMaps
 * (structured-content-tools 1.3.11 pulls in Elasticsearch 1.x); same algorithm.
 */
public final class StructureUtils {
    private StructureUtils() {
    }

    @SuppressWarnings("unchecked")
    public static void putValueIntoMapOfMaps(Map<String, Object> map, String field, Object value) {
        if (field == null || field.trim().isEmpty()) {
            throw new IllegalArgumentException("field argument must be defined");
        }
        if (field.contains(".")) {
            String[] tokens = field.split("\\.");
            int last = tokens.length - 1;
            Map<String, Object> current = map;
            for (int i = 0; i <= last; i++) {
                String tok = tokens[i];
                if (i == last) {
                    current.put(tok, value);
                } else {
                    Object o = current.get(tok);
                    if (o == null) {
                        o = new LinkedHashMap<String, Object>();
                        current.put(tok, o);
                    } else if (!(o instanceof Map)) {
                        throw new IllegalArgumentException("Cant put value for field '" + field
                            + "' because some element in the path is not Map");
                    }
                    current = (Map<String, Object>) o;
                }
            }
        } else {
            map.put(field, value);
        }
    }
}
