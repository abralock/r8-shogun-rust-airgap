package de.terrestris.shoguncore.dao;

import de.terrestris.shoguncore.model.File;
import de.terrestris.shoguncore.model.ImageFile;
import org.springframework.stereotype.Repository;


/**
 * @author Johannes Weskamm
 */
@Repository("imageFileDao")
public class ImageFileDao<E extends ImageFile> // r8 modernisation: was <E extends File>; Spring 7 generic autowiring is stricter
    extends FileDao<E> {

    /**
     * Public default constructor for this DAO.
     */
    @SuppressWarnings("unchecked")
    public ImageFileDao() {
        super((Class<E>) ImageFile.class);
    }

    /**
     * Constructor that has to be called by subclasses.
     *
     * @param clazz
     */
    protected ImageFileDao(Class<E> clazz) {
        super(clazz);
    }
}
