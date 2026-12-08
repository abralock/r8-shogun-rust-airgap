package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.Predicate;

public class NullExpression implements Criterion {
    private final String propertyName;

    NullExpression(String propertyName) {
        this.propertyName = propertyName;
    }

    @Override
    public Predicate toPredicate(CriteriaBuilder cb, PathResolver paths) {
        return cb.isNull(paths.get(propertyName));
    }
}
