package de.terrestris.shoguncore.hibernate;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;
import org.joda.time.LocalDate;

/** r8 modernisation: replaces jadira's PersistentLocalDate user type (Hibernate 5 only). */
@Converter
public class JodaLocalDateConverter implements AttributeConverter<LocalDate, java.sql.Date> {
    @Override
    public java.sql.Date convertToDatabaseColumn(LocalDate attribute) {
        return attribute == null ? null
            : java.sql.Date.valueOf(java.time.LocalDate.of(attribute.getYear(), attribute.getMonthOfYear(), attribute.getDayOfMonth()));
    }

    @Override
    public LocalDate convertToEntityAttribute(java.sql.Date dbData) {
        if (dbData == null) {
            return null;
        }
        java.time.LocalDate d = dbData.toLocalDate();
        return new LocalDate(d.getYear(), d.getMonthValue(), d.getDayOfMonth());
    }
}
