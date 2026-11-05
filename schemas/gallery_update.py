from schemas.gallery_create import GalleryCreate

GalleryUpdate = GalleryCreate.as_optional("GalleryUpdate")
