"""Public, read-only catalog endpoints: products, categories, brands, search, try-on models."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app import repository as repo
from app.media import base_url
from app.schemas import (
    BrandList,
    CategoryList,
    ProductDetail,
    ProductPage,
    SearchPage,
    TryOnModel,
    TryOnModelList,
)

router = APIRouter(tags=["catalog"])

SortParam = Query(None, enum=list(repo.SORT_MAP.keys()), description=f"Default: {repo.DEFAULT_SORT}")


@router.get("/products", response_model=ProductPage, summary="List products")
def list_products(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    category: str | None = Query(None, description="Category slug; a parent slug such as 'men' includes its children"),
    brand: str | None = Query(None, description="Brand slug"),
    vendor: str | None = Query(None, description="Alias for brand"),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    size: str | None = None,
    q: str | None = Query(None, description="Free-text search over name, brand and type"),
    tryon: bool | None = Query(None, description="Only products that can be used for virtual try-on"),
    gender: Literal["men", "women"] | None = Query(
        None, description="Men or women section (from the category, else the product name)"
    ),
    has_image: bool | None = Query(None, description="Only products that have a photo"),
    in_stock: bool | None = None,
    sort: str | None = SortParam,
    base: str = Depends(base_url),
):
    flt = repo.ProductFilter(
        category=category,
        brand=brand or vendor,
        min_price=min_price,
        max_price=max_price,
        size=size,
        q=q,
        tryon=tryon,
        in_stock=in_stock,
        gender=gender,
        has_image=has_image,
    )
    return repo.list_products(flt, sort, page, limit, base)


@router.get("/products/{product_id}", response_model=ProductDetail, summary="Get one product")
def get_product(
    product_id: str = Path(..., max_length=64, examples=["37014679"]),
    base: str = Depends(base_url),
):
    product = repo.get_product(product_id, base)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


@router.get("/categories", response_model=CategoryList, summary="List categories")
def list_categories():
    return {"data": repo.list_categories()}


@router.get("/categories/{id_or_slug}/products", response_model=ProductPage, summary="Products in a category")
def category_products(
    id_or_slug: str,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    sort: str | None = SortParam,
    base: str = Depends(base_url),
):
    category_id = repo.find_category_id(id_or_slug)
    if category_id is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return repo.list_products(repo.ProductFilter(category_id=category_id), sort, page, limit, base)


@router.get("/brands", response_model=BrandList, summary="List brands")
def list_brands(search: str | None = None):
    return {"data": repo.list_brands(search)}


@router.get("/brands/{id_or_slug}/products", response_model=ProductPage, summary="Products of a brand")
def brand_products(
    id_or_slug: str,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    sort: str | None = SortParam,
    base: str = Depends(base_url),
):
    brand_id = repo.find_brand_id(id_or_slug)
    if brand_id is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    return repo.list_products(repo.ProductFilter(brand_id=brand_id), sort, page, limit, base)


@router.get("/search", response_model=SearchPage, summary="Search products")
def search_products(
    q: str = Query(..., min_length=1, max_length=100, description="Matches product name, brand or type"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    min_price: float | None = Query(None, ge=0),
    max_price: float | None = Query(None, ge=0),
    sort: str | None = SortParam,
    base: str = Depends(base_url),
):
    result = repo.list_products(
        repo.ProductFilter(q=q, min_price=min_price, max_price=max_price), sort, page, limit, base
    )
    return {**result, "query": q, "result_count": result["pagination"]["total"]}


@router.get("/tryon-models", response_model=TryOnModelList, summary="Default people for the try-on preview")
def list_tryon_models(
    gender: Literal["men", "women"] | None = None,
    base: str = Depends(base_url),
):
    return {"data": repo.list_tryon_models(gender, base)}


@router.get("/tryon-models/{model_id}", response_model=TryOnModel, summary="Get one try-on model")
def get_tryon_model(model_id: int, base: str = Depends(base_url)):
    model = repo.get_tryon_model(model_id, base)
    if not model:
        raise HTTPException(status_code=404, detail="Try-on model not found")
    return model
