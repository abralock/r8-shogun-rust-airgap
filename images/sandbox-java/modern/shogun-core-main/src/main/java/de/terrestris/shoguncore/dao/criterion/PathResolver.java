package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.criteria.From;
import jakarta.persistence.criteria.Path;

import java.util.Map;

/** Resolves "prop", "prop.sub" and "alias.prop" against the root and the aliases of a {@link Criteria}. */
public class PathResolver {
    private final From<?, ?> root;
    private final Map<String, From<?, ?>> aliases;

    public PathResolver(From<?, ?> root, Map<String, From<?, ?>> aliases) {
        this.root = root;
        this.aliases = aliases;
    }

    public Path<Object> get(String propertyName) {
        String[] parts = propertyName.split("\\.");
        Path<?> p;
        int i = 0;
        if (parts.length > 1 && aliases.containsKey(parts[0])) {
            p = aliases.get(parts[0]);
            i = 1;
        } else {
            p = root;
        }
        for (; i < parts.length; i++) {
            p = p.get(parts[i]);
        }
        @SuppressWarnings("unchecked")
        Path<Object> result = (Path<Object>) p;
        return result;
    }
}
