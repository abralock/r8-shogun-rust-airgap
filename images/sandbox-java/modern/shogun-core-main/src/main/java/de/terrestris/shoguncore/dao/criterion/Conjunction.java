package de.terrestris.shoguncore.dao.criterion;

public class Conjunction extends Junction {
    Conjunction(Criterion... c) {
        super(true, c);
    }
}
