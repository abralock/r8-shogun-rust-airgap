package de.terrestris.shoguncore.util.web;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.hibernate.FlushMode;
import org.hibernate.Session;
import org.hibernate.SessionFactory;
import org.springframework.orm.jpa.hibernate.SessionHolder;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.context.WebApplicationContext;
import org.springframework.web.context.support.WebApplicationContextUtils;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;

/**
 * r8 modernisation: port of Spring 5's org.springframework.orm.hibernate5.support.OpenSessionInViewFilter
 * (removed in Spring 7): binds a Hibernate Session (flush mode MANUAL) to the thread for the whole request,
 * so lazy associations can be serialized to JSON.
 */
public class OpenSessionInViewFilter extends OncePerRequestFilter {

    private String sessionFactoryBeanName = "sessionFactory";

    public void setSessionFactoryBeanName(String sessionFactoryBeanName) {
        this.sessionFactoryBeanName = sessionFactoryBeanName;
    }

    @Override
    protected boolean shouldNotFilterAsyncDispatch() {
        return false;
    }

    @Override
    protected boolean shouldNotFilterErrorDispatch() {
        return false;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain filterChain)
        throws ServletException, IOException {
        WebApplicationContext wac = WebApplicationContextUtils.getRequiredWebApplicationContext(getServletContext());
        SessionFactory sessionFactory = wac.getBean(sessionFactoryBeanName, SessionFactory.class);
        boolean participate = TransactionSynchronizationManager.hasResource(sessionFactory);
        Session session = null;
        if (!participate) {
            session = sessionFactory.openSession();
            session.setHibernateFlushMode(FlushMode.MANUAL);
            TransactionSynchronizationManager.bindResource(sessionFactory, new SessionHolder(session));
        }
        try {
            filterChain.doFilter(request, response);
        } finally {
            if (!participate) {
                TransactionSynchronizationManager.unbindResource(sessionFactory);
                session.close();
            }
        }
    }
}
