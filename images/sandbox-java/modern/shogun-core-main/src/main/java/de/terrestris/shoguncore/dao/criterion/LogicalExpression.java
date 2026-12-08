package de.terrestris.shoguncore.dao.criterion;

public class LogicalExpression extends Junction {
    LogicalExpression(boolean and, Criterion lhs, Criterion rhs) {
        super(and, lhs, rhs);
    }
}
