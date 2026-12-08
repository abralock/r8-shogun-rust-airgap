package de.terrestris.shoguncore.hibernate;

import jakarta.persistence.AttributeConverter;
import jakarta.persistence.Converter;
import org.joda.time.DateTime;
import org.joda.time.ReadableDateTime;

import java.sql.Timestamp;

/**
 * r8 modernisation: replaces jadira's PersistentDateTime user type (Hibernate 5 only).
 * Same storage: "timestamp" (without time zone) in the JVM default zone.
 */
@Converter
public class JodaDateTimeConverter implements AttributeConverter<ReadableDateTime, Timestamp> {
    @Override
    public Timestamp convertToDatabaseColumn(ReadableDateTime attribute) {
        return attribute == null ? null : new Timestamp(attribute.getMillis());
    }

    @Override
    public ReadableDateTime convertToEntityAttribute(Timestamp dbData) {
        return dbData == null ? null : new DateTime(dbData.getTime());
    }
}
