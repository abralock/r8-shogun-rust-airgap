package de.terrestris.shoguncore.hibernate;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

/**
 * r8 modernisation: marks the to-one associations that were mapped with Hibernate 5's
 * {@code @Cascade(CascadeType.SAVE_UPDATE)} (removed in Hibernate 7). The cascade itself is
 * emulated by {@code GenericHibernateDao#saveOrUpdate}: transient targets are persisted, detached
 * targets are "updated" (their state copied onto the persistent row) and stay referenced as given.
 */
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.FIELD)
public @interface CascadeSaveUpdate {
}
