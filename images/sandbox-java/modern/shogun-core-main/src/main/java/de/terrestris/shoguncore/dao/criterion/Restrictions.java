package de.terrestris.shoguncore.dao.criterion;

/** Subset of the Hibernate 5 {@code Restrictions} factory that shogun-core uses. */
public final class Restrictions {
    private Restrictions() {
    }

    public static SimpleExpression eq(String propertyName, Object value) {
        return new SimpleExpression(propertyName, value);
    }

    public static Criterion isNull(String propertyName) {
        return new NullExpression(propertyName);
    }

    public static LogicalExpression and(Criterion lhs, Criterion rhs) {
        return new LogicalExpression(true, lhs, rhs);
    }

    public static Conjunction and(Criterion... predicates) {
        return new Conjunction(predicates);
    }

    public static LogicalExpression or(Criterion lhs, Criterion rhs) {
        return new LogicalExpression(false, lhs, rhs);
    }

    public static Disjunction or(Criterion... predicates) {
        return new Disjunction(predicates);
    }
}
