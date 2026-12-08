package de.terrestris.shoguncore.util.web;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.security.web.firewall.RequestRejectedException;
import org.springframework.security.web.firewall.RequestRejectedHandler;

/**
 * r8 modernisation: Spring Security 5.5 let a RequestRejectedException (e.g. "//" in the URL) propagate,
 * so the container answered 500; Spring Security 6+ answers 400 by default. This restores the old behaviour.
 */
public class RethrowingRequestRejectedHandler implements RequestRejectedHandler {
    @Override
    public void handle(HttpServletRequest request, HttpServletResponse response,
                       RequestRejectedException requestRejectedException) {
        throw requestRejectedException;
    }
}
