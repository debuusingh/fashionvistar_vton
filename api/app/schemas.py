"""Response shapes. These also drive the generated docs at /docs."""

from datetime import datetime

from pydantic import BaseModel


class Pagination(BaseModel):
    page: int
    limit: int
    total: int
    has_more: bool


class Product(BaseModel):
    product_id: str
    name: str
    type: str | None
    gender: str
    brand: str
    category: str | None
    category_slug: str | None
    price: float
    mrp: float | None
    discount_percent: float | None
    rating: float | None
    rating_count: int
    sizes: list[str]
    image_url: str | None
    in_stock: bool
    is_sponsored: bool
    tryon_supported: bool
    affiliate_redirect_url: str | None


class ProductDetails(BaseModel):
    description: str | None = None
    fit: str | None = None
    fabric: str | None = None
    pattern: str | None = None
    sustainable: str | None = None
    material_care: str | None = None


class ProductDetail(Product):
    brand_slug: str
    images: list[str]
    details: ProductDetails = ProductDetails()
    product_url: str | None
    scraped_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None


class ProductPage(BaseModel):
    data: list[Product]
    pagination: Pagination


class SearchPage(ProductPage):
    query: str
    result_count: int


class Category(BaseModel):
    category_id: int
    name: str
    slug: str
    parent_category_id: int | None
    product_count: int


class Brand(BaseModel):
    brand_id: int
    name: str
    slug: str
    logo_url: str | None
    product_count: int


class TryOnModel(BaseModel):
    id: int
    gender: str
    name: str
    image_url: str
    is_default: bool


class CategoryList(BaseModel):
    data: list[Category]


class BrandList(BaseModel):
    data: list[Brand]


class TryOnModelList(BaseModel):
    data: list[TryOnModel]
