package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.Predicate;

/**
 * r8 modernisation: minimal replacement for the legacy Hibernate 5
 * {@code org.hibernate.criterion.Criterion} (removed in Hibernate 6), built on
 * the JPA criteria API.
 */
public interface Criterion {
    Predicate toPredicate(CriteriaBuilder cb, PathResolver paths);
}
