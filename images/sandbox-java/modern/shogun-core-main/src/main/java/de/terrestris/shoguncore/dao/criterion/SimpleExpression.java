package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.Predicate;

/** property = value (like Hibernate 5, a null value matches nothing: "prop = null"). */
public class SimpleExpression implements Criterion {
    private final String propertyName;
    private final Object value;

    SimpleExpression(String propertyName, Object value) {
        this.propertyName = propertyName;
        this.value = value;
    }

    @Override
    public Predicate toPredicate(CriteriaBuilder cb, PathResolver paths) {
        if (value == null) {
            return cb.disjunction();
        }
        return cb.equal(paths.get(propertyName), value);
    }

    @Override
    public String toString() {
        return propertyName + "=" + value;
    }
}
