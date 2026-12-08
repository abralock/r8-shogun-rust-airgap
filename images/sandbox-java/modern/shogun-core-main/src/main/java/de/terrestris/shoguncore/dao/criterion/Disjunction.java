package de.terrestris.shoguncore.dao.criterion;

public class Disjunction extends Junction {
    Disjunction(Criterion... c) {
        super(false, c);
    }
}
