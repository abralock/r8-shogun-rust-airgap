package de.terrestris.shoguncore.util.bean;

import org.springframework.beans.BeansException;
import org.springframework.beans.factory.config.BeanDefinitionHolder;
import org.springframework.beans.factory.config.BeanFactoryPostProcessor;
import org.springframework.beans.factory.config.ConfigurableListableBeanFactory;
import org.springframework.beans.factory.config.DependencyDescriptor;
import org.springframework.beans.factory.support.DefaultListableBeanFactory;
import org.springframework.context.annotation.ContextAnnotationAutowireCandidateResolver;
import org.springframework.core.ResolvableType;
import org.springframework.stereotype.Component;

/**
 * r8 modernisation: shogun-core's generic services/DAOs (e.g. {@code setDao(D dao)} with a
 * {@code @Qualifier}) relied on Spring 5's lenient fallback for dependency types with
 * unresolvable generics. Spring 6/7 no longer matches them ("No qualifying bean of type '?'").
 * This restores the old fallback: if the dependency type cannot be resolved, generics are not
 * checked (qualifiers still are).
 */
@Component
public class LenientGenericsAutowireConfigurer implements BeanFactoryPostProcessor {

    @Override
    public void postProcessBeanFactory(ConfigurableListableBeanFactory beanFactory) throws BeansException {
        if (beanFactory instanceof DefaultListableBeanFactory dlbf) {
            dlbf.setAutowireCandidateResolver(new ContextAnnotationAutowireCandidateResolver() {
                @Override
                protected boolean checkGenericTypeMatch(BeanDefinitionHolder bdHolder, DependencyDescriptor descriptor) {
                    if (super.checkGenericTypeMatch(bdHolder, descriptor)) {
                        return true;
                    }
                    ResolvableType dependencyType = descriptor.getResolvableType();
                    return dependencyType.resolve() == null || dependencyType.hasUnresolvableGenerics();
                }
            });
        }
    }
}
