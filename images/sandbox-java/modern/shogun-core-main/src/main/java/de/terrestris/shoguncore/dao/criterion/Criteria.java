package de.terrestris.shoguncore.dao.criterion;

import jakarta.persistence.Tuple;
import jakarta.persistence.criteria.CriteriaBuilder;
import jakarta.persistence.criteria.CriteriaQuery;
import jakarta.persistence.criteria.From;
import jakarta.persistence.criteria.Predicate;
import jakarta.persistence.criteria.Root;
import jakarta.persistence.criteria.Selection;
import org.hibernate.NonUniqueResultException;
import org.hibernate.Session;
import org.hibernate.query.Query;

import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.Collections;

/**
 * r8 modernisation: a small stand-in for the Hibernate 5 legacy {@code org.hibernate.Criteria}
 * (removed in Hibernate 6), covering what shogun-core uses: restrictions, inner-join aliases,
 * orders, paging, DISTINCT_ROOT_ENTITY (in-memory de-duplication, as Hibernate 5 did),
 * property projections with an alias-to-bean transformer, and row count.
 */
public class Criteria<E> {

    private final Session session;
    private final Class<E> entityClass;
    private final List<Criterion> criterions = new ArrayList<>();
    private final Map<String, String> aliases = new LinkedHashMap<>(); // alias -> path
    private final List<Order> orders = new ArrayList<>();
    private Integer firstResult;
    private Integer maxResults;
    private boolean distinctRootEntity;
    private boolean cacheable;
    private List<String> beanProperties;

    public Criteria(Session session, Class<E> entityClass) {
        this.session = session;
        this.entityClass = entityClass;
    }

    public Criteria<E> add(Criterion c) {
        if (c != null) {
            criterions.add(c);
        }
        return this;
    }

    public Criteria<E> createAlias(String associationPath, String alias) {
        aliases.put(alias, associationPath);
        return this;
    }

    public Criteria<E> addOrder(Order order) {
        orders.add(order);
        return this;
    }

    public Criteria<E> setFirstResult(int firstResult) {
        this.firstResult = firstResult;
        return this;
    }

    public Criteria<E> setMaxResults(int maxResults) {
        this.maxResults = maxResults;
        return this;
    }

    public Criteria<E> setCacheable(Boolean cacheable) {
        this.cacheable = cacheable != null && cacheable;
        return this;
    }

    public Criteria<E> setDistinctRootEntity(boolean distinct) {
        this.distinctRootEntity = distinct;
        return this;
    }

    /** Projections.property(...) for each name + Transformers.aliasToBean(entityClass). */
    public Criteria<E> setBeanProjection(List<String> propertyNames) {
        this.beanProperties = propertyNames;
        return this;
    }

    private Map<String, From<?, ?>> join(Root<?> root) {
        Map<String, From<?, ?>> joined = new LinkedHashMap<>();
        for (Map.Entry<String, String> a : aliases.entrySet()) {
            PathResolver pr = new PathResolver(root, joined);
            String path = a.getValue();
            From<?, ?> from;
            int dot = path.indexOf('.');
            if (dot > 0 && joined.containsKey(path.substring(0, dot))) {
                from = joined.get(path.substring(0, dot)).join(path.substring(dot + 1));
            } else {
                from = root.join(path);
            }
            joined.put(a.getKey(), from);
        }
        return joined;
    }

    private Predicate[] predicates(CriteriaBuilder cb, PathResolver paths) {
        Predicate[] ps = new Predicate[criterions.size()];
        for (int i = 0; i < ps.length; i++) {
            ps[i] = criterions.get(i).toPredicate(cb, paths);
        }
        return ps;
    }

    private void applyPaging(Query<?> q) {
        if (firstResult != null) {
            q.setFirstResult(firstResult);
        }
        if (maxResults != null) {
            q.setMaxResults(maxResults);
        }
        q.setCacheable(cacheable);
    }

    @SuppressWarnings("unchecked")
    public List<E> list() {
        CriteriaBuilder cb = session.getCriteriaBuilder();
        if (beanProperties != null) {
            CriteriaQuery<Tuple> q = cb.createTupleQuery();
            Root<E> root = q.from(entityClass);
            PathResolver paths = new PathResolver(root, join(root));
            List<Selection<?>> sel = new ArrayList<>();
            for (String p : beanProperties) {
                sel.add(paths.get(p).alias(p.replace('.', '_')));
            }
            q.multiselect(sel).where(predicates(cb, paths));
            addOrders(cb, q, paths);
            Query<Tuple> query = session.createQuery(q);
            applyPaging(query);
            List<E> result = new ArrayList<>();
            for (Tuple t : query.getResultList()) {
                E bean = instantiate();
                for (int i = 0; i < beanProperties.size(); i++) {
                    setProperty(bean, beanProperties.get(i), t.get(i));
                }
                result.add(bean);
            }
            return result;
        }
        CriteriaQuery<E> q = cb.createQuery(entityClass);
        Root<E> root = q.from(entityClass);
        PathResolver paths = new PathResolver(root, join(root));
        q.select(root).where(predicates(cb, paths));
        addOrders(cb, q, paths);
        Query<E> query = session.createQuery(q);
        applyPaging(query);
        List<E> list = query.getResultList();
        if (distinctRootEntity) {
            Set<Object> seen = Collections.newSetFromMap(new IdentityHashMap<>());
            List<E> distinct = new ArrayList<>(list.size());
            for (E e : list) {
                if (seen.add(e)) {
                    distinct.add(e);
                }
            }
            return distinct;
        }
        return new ArrayList<>(list);
    }

    private void addOrders(CriteriaBuilder cb, CriteriaQuery<?> q, PathResolver paths) {
        if (!orders.isEmpty()) {
            List<jakarta.persistence.criteria.Order> os = new ArrayList<>();
            for (Order o : orders) {
                os.add(o.isAscending() ? cb.asc(paths.get(o.getPropertyName())) : cb.desc(paths.get(o.getPropertyName())));
            }
            q.orderBy(os);
        }
    }

    public E uniqueResult() {
        List<E> list = list();
        if (list.isEmpty()) {
            return null;
        }
        Set<Object> distinct = Collections.newSetFromMap(new IdentityHashMap<>());
        distinct.addAll(list);
        if (distinct.size() > 1) {
            throw new NonUniqueResultException(list.size());
        }
        return list.get(0);
    }

    public Long count() {
        CriteriaBuilder cb = session.getCriteriaBuilder();
        CriteriaQuery<Long> q = cb.createQuery(Long.class);
        Root<E> root = q.from(entityClass);
        PathResolver paths = new PathResolver(root, join(root));
        q.select(cb.count(root)).where(predicates(cb, paths));
        return session.createQuery(q).getSingleResult();
    }

    private E instantiate() {
        try {
            Constructor<E> c = entityClass.getDeclaredConstructor();
            c.setAccessible(true);
            return c.newInstance();
        } catch (ReflectiveOperationException e) {
            throw new IllegalStateException("Could not instantiate " + entityClass.getName(), e);
        }
    }

    /** like Hibernate 5 aliasToBean: setter first, then field (searching superclasses). */
    private static void setProperty(Object bean, String name, Object value) {
        String setter = "set" + Character.toUpperCase(name.charAt(0)) + name.substring(1);
        for (Class<?> c = bean.getClass(); c != null && c != Object.class; c = c.getSuperclass()) {
            for (Method m : c.getDeclaredMethods()) {
                if (m.getName().equals(setter) && m.getParameterCount() == 1
                    && (value == null || wrap(m.getParameterTypes()[0]).isInstance(value))) {
                    try {
                        m.setAccessible(true);
                        m.invoke(bean, value);
                        return;
                    } catch (ReflectiveOperationException e) {
                        throw new IllegalStateException(e);
                    }
                }
            }
        }
        for (Class<?> c = bean.getClass(); c != null && c != Object.class; c = c.getSuperclass()) {
            try {
                Field f = c.getDeclaredField(name);
                f.setAccessible(true);
                f.set(bean, value);
                return;
            } catch (NoSuchFieldException e) {
                // continue with superclass
            } catch (IllegalAccessException e) {
                throw new IllegalStateException(e);
            }
        }
        throw new IllegalArgumentException("Could not find setter or field for property " + name);
    }

    private static Class<?> wrap(Class<?> c) {
        if (!c.isPrimitive()) {
            return c;
        }
        if (c == int.class) return Integer.class;
        if (c == long.class) return Long.class;
        if (c == boolean.class) return Boolean.class;
        if (c == double.class) return Double.class;
        if (c == float.class) return Float.class;
        if (c == short.class) return Short.class;
        if (c == byte.class) return Byte.class;
        if (c == char.class) return Character.class;
        return c;
    }
}
