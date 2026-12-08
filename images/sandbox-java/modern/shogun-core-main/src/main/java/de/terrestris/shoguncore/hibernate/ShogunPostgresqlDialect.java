package de.terrestris.shoguncore.hibernate;

import org.hibernate.dialect.PostgreSQLDialect;

/**
 * r8 modernisation: Hibernate 7 has no PostgisPG9Dialect (hibernate-spatial contributes the geometry types
 * to the normal PostgreSQL dialect) and maps JSON/jsonb natively, so nothing is registered here any more.
 */
public class ShogunPostgresqlDialect extends PostgreSQLDialect {

    private static final long serialVersionUID = 9177170273858773475L;

    public ShogunPostgresqlDialect() {
        super();
    }

}
