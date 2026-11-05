from schemas.product_create import ProductCreate

ProductUpdate = ProductCreate.as_optional("ProductUpdate")
