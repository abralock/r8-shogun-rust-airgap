package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.Predicate;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** AND/OR of criterions; like Hibernate 5 an empty junction is "1=1". */
public class Junction implements Criterion {
    private final boolean and;
    private final List<Criterion> conditions = new ArrayList<>();

    Junction(boolean and, Criterion... conditions) {
        this.and = and;
        this.conditions.addAll(Arrays.asList(conditions));
    }

    public Junction add(Criterion c) {
        conditions.add(c);
        return this;
    }

    @Override
    public Predicate toPredicate(CriteriaBuilder cb, PathResolver paths) {
        if (conditions.isEmpty()) {
            return cb.conjunction();
        }
        Predicate[] ps = new Predicate[conditions.size()];
        for (int i = 0; i < ps.length; i++) {
            ps[i] = conditions.get(i).toPredicate(cb, paths);
        }
        return and ? cb.and(ps) : cb.or(ps);
    }
}
