package de.terrestris.shoguncore.util.web;

import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;
import org.springframework.web.filter.UrlHandlerFilter;

import java.io.IOException;

/**
 * r8 modernisation: Spring MVC 5 matched "/x/" against a "/x" mapping (trailing slash match);
 * Spring 6 dropped that and Spring 7 removed the option. This filter (mapped after the security
 * filters, so security still sees the original URL) strips one trailing slash before the request
 * reaches the DispatcherServlet.
 */
public class TrailingSlashMatchFilter implements Filter {

    private final UrlHandlerFilter delegate = UrlHandlerFilter.trailingSlashHandler("/**").wrapRequest().build();

    @Override
    public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain)
        throws IOException, ServletException {
        delegate.doFilter(request, response, chain);
    }
}
